// Runs against the dev compose stack: frontend on :8080, API on :8000 (different origins, so CORS is exercised).
module.exports = {
  testDir: ".",
  timeout: 180000,
  workers: 1,
  reporter: "list",
  outputDir: "test-results",
  use: { baseURL: process.env.FRONTEND_URL || "http://localhost:8080", headless: true },
};
