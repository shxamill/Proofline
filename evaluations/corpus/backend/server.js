const express = require("express");
const rateLimit = require("express-rate-limit");
const connectDatabase = require("./models/database");

const app = express();
app.use(express.json({ limit: "100kb" }));

// Slows down password guessing.
app.use("/api/user/login", rateLimit({ windowMs: 15 * 60 * 1000, max: 20 }));

app.use("/api/user", require("./routes/userRoutes"));
app.use("/api/order", require("./routes/orderRoutes"));
app.use("/api/menu", require("./routes/menuRoutes"));

connectDatabase().then(() => app.listen(process.env.PORT || 4000));
