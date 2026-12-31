const mongoose = require("mongoose");

const orderSchema = new mongoose.Schema({
  userId: { type: String, required: true },
  items: { type: Array, required: true },
  amount: { type: Number, required: true },
  address: { type: Object, required: true },
  status: { type: String, default: "Preparing" },
  paid: { type: Boolean, default: false },
  checkoutSessionId: { type: String },
});

module.exports = mongoose.model("order", orderSchema);
