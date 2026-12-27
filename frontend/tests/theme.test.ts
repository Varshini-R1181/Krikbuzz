import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import { runInNewContext } from "node:vm";
import {
  applyTheme,
  getInitialTheme,
  getThemeToggleLabel,
  readThemePreference,
  resolveTheme,
  saveThemePreference,
  THEME_STORAGE_KEY,
} from "../src/lib/theme.ts";

test("theme defaults to dark regardless of system setting and explicit preferences take priority", () => {
  assert.equal(resolveTheme(null), "dark");
  assert.equal(resolveTheme("light"), "light");
  assert.equal(resolveTheme("dark"), "dark");
});

test("theme toggle exposes an accessible action label for the next theme", () => {
  assert.equal(getThemeToggleLabel("dark"), "Switch to light theme");
  assert.equal(getThemeToggleLabel("light"), "Switch to dark theme");
});

test("theme storage reads and writes are guarded and reject invalid values", () => {
  const values = new Map<string, string>();
  const storage = {
    getItem: (key: string) => values.get(key) ?? null,
    setItem: (key: string, value: string) => values.set(key, value),
  };
  assert.equal(readThemePreference(storage), null);
  assert.equal(saveThemePreference("dark", storage), true);
  assert.equal(values.get(THEME_STORAGE_KEY), "dark");
  assert.equal(readThemePreference(storage), "dark");
  values.set(THEME_STORAGE_KEY, "auto");
  assert.equal(readThemePreference(storage), null);

  const blockedStorage = {
    getItem: () => {
      throw new Error("storage blocked");
    },
    setItem: () => {
      throw new Error("storage blocked");
    },
  };
  assert.equal(readThemePreference(blockedStorage), null);
  assert.equal(saveThemePreference("light", blockedStorage), false);
});

test("initial theme honors the prepaint root attribute, saved choice, then dark default", () => {
  assert.equal(
    getInitialTheme({ dataset: { theme: "light" } }, {
      getItem: () => "dark",
      setItem: () => undefined,
    }),
    "light",
  );
  assert.equal(
    getInitialTheme({ dataset: {} }, {
      getItem: () => "dark",
      setItem: () => undefined,
    }),
    "dark",
  );
  assert.equal(
    getInitialTheme({ dataset: {} }, {
      getItem: () => null,
      setItem: () => undefined,
    }),
    "dark",
  );
  assert.equal(
    getInitialTheme({ dataset: {} }, {
      getItem: () => "light",
      setItem: () => undefined,
    }),
    "light",
  );
  const root = { dataset: {} as { theme?: string } };
  applyTheme("light", root);
  assert.equal(root.dataset.theme, "light");
});

test("external theme bootstrap runs before the app and selects explicit or dark default", async () => {
  const html = await readFile(new URL("../index.html", import.meta.url), "utf8");
  const bootstrapUrl = "/theme-bootstrap.js";
  assert.ok(html.indexOf(`<script src="${bootstrapUrl}"></script>`) < html.indexOf('type="module"'));
  const bootstrap = await readFile(
    new URL("../public/theme-bootstrap.js", import.meta.url),
    "utf8",
  );

  function boot(preference: string | null, systemIsDark: boolean, storageThrows = false) {
    const root = { dataset: {} as { theme?: string } };
    let matchMediaCalls = 0;
    runInNewContext(bootstrap, {
      window: {
        localStorage: {
          getItem: () => {
            if (storageThrows) throw new Error("storage blocked");
            return preference;
          },
        },
        matchMedia: () => {
          matchMediaCalls += 1;
          return { matches: systemIsDark };
        },
      },
      document: { documentElement: root },
    });
    return { theme: root.dataset.theme, matchMediaCalls };
  }

  assert.deepEqual(boot("light", true), { theme: "light", matchMediaCalls: 0 });
  assert.deepEqual(boot("light", false), { theme: "light", matchMediaCalls: 0 });
  assert.deepEqual(boot(null, true), { theme: "dark", matchMediaCalls: 0 });
  assert.deepEqual(boot(null, false), { theme: "dark", matchMediaCalls: 0 });
  assert.deepEqual(boot(null, false, true), { theme: "dark", matchMediaCalls: 0 });
});

test("service worker caches the prepaint bootstrap under a bumped shell version", async () => {
  const worker = await readFile(new URL("../public/sw.js", import.meta.url), "utf8");
  assert.match(worker, /CACHE_NAME = "krikbuzz-shell-v6"/);
  assert.match(worker, /"\/theme-bootstrap\.js"/);
});

test("dark and light text, status, focus, and control colors meet WCAG AA contrast", async () => {
  const css = await readFile(new URL("../src/index.css", import.meta.url), "utf8");
  const rulesWithoutPalettes = css.replace(
    /:root(?:\[data-theme="light"\])?\s*\{[^}]*\}/g,
    "",
  );
  assert.doesNotMatch(
    rulesWithoutPalettes,
    /#[0-9a-f]{3,8}\b|rgba?\(/i,
    "component rules should use CSS color tokens rather than hard-coded colors",
  );
  const darkMatch = css.match(/:root\s*\{([^}]+)\}/);
  const lightMatch = css.match(/:root\[data-theme="light"\]\s*\{([^}]+)\}/);
  assert.ok(darkMatch && lightMatch);

  function declarations(block: string): Map<string, string> {
    return new Map(
      [...block.matchAll(/(--[\w-]+):\s*([^;]+);/g)].map((match) => [
        match[1],
        match[2].trim(),
      ]),
    );
  }

  function color(value: string): [number, number, number, number] {
    const hex = value.match(/^#([0-9a-f]{6})$/i);
    if (hex) {
      return [
        Number.parseInt(hex[1].slice(0, 2), 16),
        Number.parseInt(hex[1].slice(2, 4), 16),
        Number.parseInt(hex[1].slice(4, 6), 16),
        1,
      ];
    }
    const rgb = value.match(/^rgba?\(([^)]+)\)$/);
    assert.ok(rgb, `Unsupported color token: ${value}`);
    const channels = rgb[1].split(",").map((part) => Number.parseFloat(part.trim()));
    return [channels[0], channels[1], channels[2], channels[3] ?? 1];
  }

  function composite(
    foreground: [number, number, number, number],
    background: [number, number, number, number],
  ): [number, number, number, number] {
    const alpha = foreground[3];
    return [
      foreground[0] * alpha + background[0] * (1 - alpha),
      foreground[1] * alpha + background[1] * (1 - alpha),
      foreground[2] * alpha + background[2] * (1 - alpha),
      1,
    ];
  }

  function luminance([red, green, blue]: [number, number, number, number]): number {
    const linear = [red, green, blue].map((channel) => {
      const normalized = channel / 255;
      return normalized <= 0.04045
        ? normalized / 12.92
        : ((normalized + 0.055) / 1.055) ** 2.4;
    });
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2];
  }

  function ratio(
    foreground: [number, number, number, number],
    background: [number, number, number, number],
  ): number {
    const [lighter, darker] = [luminance(foreground), luminance(background)].sort(
      (a, b) => b - a,
    );
    return (lighter + 0.05) / (darker + 0.05);
  }

  const dark = declarations(darkMatch[1]);
  const light = new Map([...dark, ...declarations(lightMatch[1])]);

  for (const [themeName, variables] of [
    ["dark", dark],
    ["light", light],
  ] as const) {
    const get = (name: string) => {
      const value = variables.get(name);
      assert.ok(value, `Missing ${name} in ${themeName} theme`);
      return color(value);
    };
    const assertText = (foreground: string, background: string) => {
      let backgroundColor = get(background);
      if (backgroundColor[3] < 1) {
        backgroundColor = composite(backgroundColor, get("--surface-alt"));
      }
      const contrast = ratio(get(foreground), backgroundColor);
      assert.ok(
        contrast >= 4.5,
        `${themeName} ${foreground} on ${background}: ${contrast.toFixed(2)}:1`,
      );
    };
    const assertControl = (foreground: string, background: string) => {
      let backgroundColor = get(background);
      if (backgroundColor[3] < 1) {
        backgroundColor = composite(backgroundColor, get("--surface-alt"));
      }
      let foregroundColor = get(foreground);
      if (foregroundColor[3] < 1) {
        foregroundColor = composite(foregroundColor, backgroundColor);
      }
      const contrast = ratio(foregroundColor, backgroundColor);
      assert.ok(
        contrast >= 3,
        `${themeName} ${foreground} on ${background}: ${contrast.toFixed(2)}:1`,
      );
    };

    for (const background of ["--bg", "--surface", "--surface-alt"]) {
      assertText("--text", background);
      assertText("--muted", background);
      assertText("--accent-text", background);
    }
    assertText("--wicket-text", "--wicket-bg");
    assertText("--boundary-text", "--boundary-bg");
    assertText("--extra-text", "--extra-bg");
    assertText("--opening-text", "--opening-bg");
    assertText("--commentary-text", "--surface-alt");
    assertText("--score-divider", "--surface-alt");
    assertText("--wicket", "--surface-alt");
    assertText("--boundary", "--surface-alt");
    assertText("--extra", "--surface-alt");
    assertControl("--accent-dark", "--accent");
    assertControl("--mascot-outline", "--mascot-face");
    assertControl("--logo-outline", "--brand-ball-fill");
    assertControl("--speech-border", "--surface-alt");
    assertControl("--opening-border", "--opening-bg");

    for (const foreground of [
      "--border",
      "--focus-ring",
      "--active-nav-border",
      "--rate-border",
      "--wicket-border",
      "--boundary-border",
      "--extra-border",
      "--success-border",
      "--error-border",
    ]) {
      assertControl(foreground, "--surface");
      assertControl(foreground, "--surface-alt");
    }
  }
});
