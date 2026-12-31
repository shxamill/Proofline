const { verifyOrder } = require("../controllers/orderController");
const { fakeStripe, fakeOrder, call } = require("./helpers");

test("an unpaid session does not mark the order as paid", async () => {
  fakeStripe({ payment_status: "unpaid" });
  const order = fakeOrder({ paid: false });
  await call(verifyOrder, { orderId: order._id });
  expect(order.paid).toBe(false);
});

test("a customer cannot verify somebody else's order", async () => {
  fakeStripe({ payment_status: "paid" });
  const order = fakeOrder({ userId: "alice" });
  const response = await call(verifyOrder, { orderId: order._id }, { userId: "bob" });
  expect(response.status).toBe(404);
});
