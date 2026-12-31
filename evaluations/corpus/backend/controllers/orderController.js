const Stripe = require("stripe");
const Order = require("../models/orderModel");
const { priceOf } = require("../utils/prices");
const { applyDiscount } = require("../utils/discounts");

const stripe = new Stripe(process.env.STRIPE_SECRET_KEY);
const DELIVERY_FEE = 2.5;

async function placeOrder(req, res) {
  // Prices come from our own menu. The browser only sends item ids and quantities.
  const items = await priceOf(req.body.items);
  const total = items.reduce((sum, item) => sum + item.price * item.quantity, 0);
  const amount = applyDiscount(total, req.body.code) + DELIVERY_FEE;
  const order = await Order.create({
    userId: req.userId,
    items,
    amount,
    address: req.body.address,
  });
  const session = await stripe.checkout.sessions.create({
    mode: "payment",
    line_items: [{ price_data: toPriceData(amount), quantity: 1 }],
    metadata: { orderId: String(order._id) },
    success_url: `${process.env.SITE_URL}/verify?orderId=${order._id}`,
    cancel_url: `${process.env.SITE_URL}/cart`,
  });
  order.checkoutSessionId = session.id;
  await order.save();
  res.json({ url: session.url });
}

async function verifyOrder(req, res) {
  const order = await Order.findOne({ _id: req.body.orderId, userId: req.userId });
  if (!order) {
    return res.status(404).json({ paid: false });
  }
  const session = await stripe.checkout.sessions.retrieve(order.checkoutSessionId);
  if (session.payment_status !== "paid") {
    return res.json({ paid: false });
  }
  order.paid = true;
  await order.save();
  res.json({ paid: true });
}

function toPriceData(amount) {
  return {
    currency: "eur",
    product_data: { name: "QuickBite order" },
    unit_amount: Math.round(amount * 100),
  };
}

module.exports = { placeOrder, verifyOrder };
