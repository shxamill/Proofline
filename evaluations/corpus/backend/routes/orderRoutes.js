const router = require("express").Router();
const requireLogin = require("../middleware/auth");
const { placeOrder, verifyOrder } = require("../controllers/orderController");

router.post("/place", requireLogin, placeOrder);
router.post("/verify", requireLogin, verifyOrder);

module.exports = router;
