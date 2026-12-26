import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { anySidecarSchema, applyActualTimes, buildTimeline, displayPlan, screenGeometry, steps, stimulusAt } from "../index";

const fixture = JSON.parse(
  readFileSync(new URL("../../../../tools/vision/tests/fixtures/protocol_v2.json", import.meta.url), "utf8"),
) as Record<string, unknown>;

describe("protocole v2", () => {
  it("produit exactement la chronologie du simulateur Python (jeu d'essai commun)", () => {
    for (const [seed, expected] of Object.entries(fixture)) {
      expect(JSON.parse(JSON.stringify(buildTimeline(Number(seed))))).toEqual(expected);
    }
  });

  it("les sauts sont imprévisibles, d'au moins une demi-course, et espacés de 0,9 à 1,5 s", () => {
    for (const seed of [1, 7, 999, 2147483646]) {
      const ph = buildTimeline(seed).phases.find((p) => p.type === "saccade");
      if (ph?.type !== "saccade") throw new Error("phase absente");
      expect(ph.steps).toHaveLength(25);
      for (let i = 1; i < ph.steps.length; i++) {
        expect(Math.abs(ph.steps[i].x - ph.steps[i - 1].x)).toBeGreaterThanOrEqual(0.5);
        const next = ph.steps[i + 1]?.startMs ?? ph.endMs;
        expect(next - ph.steps[i].startMs).toBeGreaterThanOrEqual(900);
        expect(next - ph.steps[i].startMs).toBeLessThanOrEqual(1500);
      }
    }
    expect(buildTimeline(1).phases).not.toEqual(buildTimeline(2).phases);
  });

  it("l'affichage couvre toute la durée sans trou ni chevauchement", () => {
    const tl = buildTimeline(42);
    const plan = displayPlan(tl);
    expect(plan.segments[0].t0).toBe(0);
    for (let i = 1; i < plan.segments.length; i++) expect(plan.segments[i].t0).toBeCloseTo(plan.segments[i - 1].t1, 6);
    expect(plan.segments[plan.segments.length - 1].t1).toBeCloseTo(tl.durationMs, 6);
  });

  it("stimulusAt suit la chronologie, avec ou sans indice de départ", () => {
    const tl = buildTimeline(42);
    const plan = displayPlan(tl);
    let hint = 0;
    for (let t = 0; t < tl.durationMs; t += 16.7) {
      const a = stimulusAt(plan, t, hint);
      const b = stimulusAt(plan, t, 0);
      expect(a).toEqual(b);
      expect(a.x).toBeGreaterThanOrEqual(-1e-9);
      expect(a.x).toBeLessThanOrEqual(1 + 1e-9);
      hint = a.seg;
    }
    expect(stimulusAt(plan, 100, 0).dark).toBe(true);
    expect(stimulusAt(plan, 300, 0).dark).toBe(false);
    expect(stimulusAt(plan, 450, 0).dark).toBe(true);
    const fast = tl.phases.find((p) => p.type === "pursuit" && p.label === "rapide");
    if (fast?.type !== "pursuit") throw new Error("phase absente");
    expect(stimulusAt(plan, fast.startMs + 625, 0).x).toBeCloseTo(1, 6); // quart de période à 0,4 Hz
  });

  it("remplace les instants prévus par les instants réels, et ignore les relevés aberrants", () => {
    const tl = buildTimeline(3);
    const plan = displayPlan(tl);
    const segOn = plan.segments.map((s) => s.t0 + 7);
    segOn[3] = 99999;
    const on = plan.dark.map(([a]) => a + 5);
    const off = plan.dark.map(([, b]) => b + 8);
    const real = applyActualTimes(tl, plan, on, off, segOn);
    expect(real.markers[0].scheduledMs).toBe(5);
    expect(real.markers[0].durationMs).toBeCloseTo(203, 6);
    const before = tl.phases.find((p) => p.type === "saccade");
    const after = real.phases.find((p) => p.type === "saccade");
    if (before?.type !== "saccade" || after?.type !== "saccade") throw new Error("phase absente");
    expect(after.steps[5].startMs - before.steps[5].startMs).toBe(7);
  });

  it("liste les étapes dans l'ordre", () => {
    expect(steps(buildTimeline(1)).map((s) => s.label)).toEqual([
      "Repères", "Poursuite lente", "Poursuite rapide", "Sauts", "Tête à gauche", "Tête à droite",
    ]);
  });
});

describe("géométrie de l'écran", () => {
  it("iPhone 14 Pro : 852 points = 141,1 mm, course de 112 mm", () => {
    const g = screenGeometry("iPhone15,2", 852);
    expect((852 / g.ptPerInch) * 25.4).toBeCloseTo(141.1, 1);
    expect(g.travelMm).toBe(112);
    expect(g.known).toBe(true);
  });
  it("petit écran : la course se réduit pour garder les marges", () => {
    const g = screenGeometry("iPhone14,6", 667);
    expect(g.travelMm).toBeCloseTo((667 / 163) * 25.4 - 28, 3);
  });
  it("modèle inconnu : valeur par défaut, signalée", () => {
    expect(screenGeometry("iPad99,1", 900).known).toBe(false);
    expect(screenGeometry(null, 900).ptPerInch).toBeCloseTo(153.33, 2);
  });
});

describe("fiche v2", () => {
  it("accepte une fiche complète et refuse une course nulle", () => {
    const tl = buildTimeline(1);
    const sc = {
      schemaVersion: 2, sessionId: "t", clock: { domain: "ui-frame", t0Monotonic: 0, t0Wall: 1 },
      recording: { requestedQuality: "1080p", mirror: false, orientation: "landscape" },
      device: { modelId: "iPhone15,2", screenPt: [852, 393], ptPerInch: 153.33 },
      stimulus: { travelMm: 112, protocolVersion: 2, seed: 1 }, syncMarkers: tl.markers, phases: tl.phases,
    };
    expect(anySidecarSchema.safeParse(sc).success).toBe(true);
    expect(anySidecarSchema.safeParse({ ...sc, stimulus: { ...sc.stimulus, travelMm: 0 } }).success).toBe(false);
  });
});
