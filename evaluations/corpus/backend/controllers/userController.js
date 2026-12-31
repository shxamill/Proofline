const bcrypt = require("bcrypt");
const jwt = require("jsonwebtoken");
const validator = require("validator");
const User = require("../models/userModel");

const MIN_PASSWORD_LENGTH = 8;

function createToken(id) {
  return jwt.sign({ id }, process.env.JWT_SECRET);
}

async function register(req, res) {
  const { name, email, password } = req.body;
  if (!validator.isEmail(email)) {
    return res.status(400).json({ message: "Invalid email" });
  }
  if (password.length < MIN_PASSWORD_LENGTH) {
    return res.status(400).json({ message: "Password too short" });
  }
  const passwordHash = await bcrypt.hash(password, 10);
  const user = await User.create({ name, email, passwordHash });
  res.json({ token: createToken(user._id) });
}

async function login(req, res) {
  const user = await User.findOne({ email: String(req.body.email) });
  const matches = user && (await bcrypt.compare(req.body.password, user.passwordHash));
  if (!matches) {
    return res.status(401).json({ message: "Wrong email or password" });
  }
  res.json({ token: createToken(user._id) });
}

module.exports = { register, login };
