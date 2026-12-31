const { applyDiscount } = require("../utils/discounts");

test("WELCOME10 takes ten percent off", () => {
  expect(applyDiscount(50, "WELCOME10")).toBeCloseTo(45);
});

test("an unknown code changes nothing", () => {
  expect(applyDiscount(50, "FREE")).toBe(50);
});
