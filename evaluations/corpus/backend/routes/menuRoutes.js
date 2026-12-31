const router = require("express").Router();
const multer = require("multer");
const Dish = require("../models/dishModel");

const upload = multer({ dest: "uploads/" });

router.get("/list", async (req, res) => res.json(await Dish.find()));

// TODO: anyone can call this. Only restaurant owners should be allowed to.
router.post("/add", upload.single("photo"), async (req, res) => {
  const { name, price } = req.body;
  res.json(await Dish.create({ name, price, photo: req.file.filename }));
});

module.exports = router;
