import "@testing-library/jest-dom/vitest";

// A draft kept for the trip to sign-in lives in sessionStorage; no test may see another's.
afterEach(() => sessionStorage.clear());
