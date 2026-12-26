import * as Sentry from "@sentry/nextjs";

export async function register() {
  if (process.env.NEXT_RUNTIME === "nodejs") {
    Sentry.init({
      dsn: process.env.SENTRY_DSN,
      tracesSampleRate: 0.1,
      enabled: process.env.NODE_ENV === "production" && !!process.env.SENTRY_DSN,
    });
    // analyses interrompues par un arrêt du serveur
    try {
      const { resumeJobs } = await import("@/lib/analysis/queue");
      const n = resumeJobs();
      if (n) console.log(`Valk : ${n} analyse(s) reprise(s)`);
    } catch (e) {
      console.error("Valk : reprise des analyses impossible", e);
    }
  }
}

export const onRequestError = Sentry.captureRequestError;
