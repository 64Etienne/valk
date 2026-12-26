// @vitest-environment node
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { compare, normCdf, normPpf, tCdf } from "../deviation";
import type { Features } from "../report";

interface Case {
  baseline: Features[];
  current: Features;
  expected: Record<string, unknown>;
  z: (number | null)[];
}
const cases = JSON.parse(
  readFileSync(resolve(__dirname, "../../../../../../tools/vision/tests/fixtures/deviation_cases.json"), "utf8"),
) as Case[];

describe("comparaison à la référence", () => {
  it("donne les mêmes résultats que la version Python calibrée par simulation", () => {
    expect(cases.length).toBeGreaterThan(20);
    for (const c of cases) {
      const r = compare(c.baseline, c.current);
      expect(r.ready).toBe(c.expected.ready);
      expect(r.level).toBe(c.expected.level);
      expect(r.profile ?? null).toBe(c.expected.profile ?? null);
      for (const k of ["score", "p", "power05"] as const) {
        const e = c.expected[k] as number | null | undefined;
        if (e == null) expect(r[k] ?? null).toBeNull();
        else expect(r[k]!).toBeCloseTo(e, 6);
      }
      r.items.forEach((it, i) => {
        if (c.z[i] == null) expect(it.z).toBeNull();
        else expect(it.z!).toBeCloseTo(c.z[i]!, 6);
      });
      expect(r.bacEstimate).toBeNull();
    }
  });

  it("valeurs de référence des lois (tables)", () => {
    expect(tCdf(2.228, 10)).toBeCloseTo(0.975, 4);
    expect(tCdf(-1.943, 6)).toBeCloseTo(0.05, 4);
    expect(tCdf(0, 5)).toBeCloseTo(0.5, 12);
    expect(normCdf(1.959964)).toBeCloseTo(0.975, 6);
    expect(normCdf(-4)).toBeCloseTo(3.167e-5, 8);
    expect(normPpf(0.99)).toBeCloseTo(2.326348, 5);
  });

  it("refuse de comparer avec moins de 3 séances sobres", () => {
    const f = { gainFast: 0.8, catchupAmp: 1.6, saccLatency: 190, holdDrift: 0.1 };
    const r = compare([f, f], f);
    expect(r.ready).toBe(false);
    expect(r.reason).toContain("2/3");
  });

  it("trois séances identiques ne rendent pas la moindre variation suspecte", () => {
    const f = { gainFast: 0.8, catchupAmp: 1.6, saccLatency: 190, holdDrift: 0.1 };
    const r = compare([f, f, f], { gainFast: 0.78, catchupAmp: 1.7, saccLatency: 194, holdDrift: 0.2 });
    expect(r.level).toBe("normal"); // un z-score classique serait infini ici
  });
});
