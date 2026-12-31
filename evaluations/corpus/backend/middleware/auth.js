const jwt = require("jsonwebtoken");

module.exports = function requireLogin(req, res, next) {
  const token = (req.headers.authorization || "").replace("Bearer ", "");
  try {
    req.userId = jwt.verify(token, process.env.JWT_SECRET).id;
    next();
  } catch (error) {
    res.status(401).json({ message: "Please sign in" });
  }
};
