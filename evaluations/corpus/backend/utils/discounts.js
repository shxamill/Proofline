const CODES = { WELCOME10: 0.1, STUDENT15: 0.15 };

function applyDiscount(total, code) {
  const share = CODES[code] || 0;
  return total * (1 - share);
}

module.exports = { applyDiscount };
