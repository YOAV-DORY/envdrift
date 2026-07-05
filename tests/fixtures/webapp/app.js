const stripe = require("stripe")(process.env.STRIPE_KEY);

const dbUrl = process.env['DATABASE_URL'];
const apiBase = import.meta.env.VITE_API_BASE;
const mode = process.env.NODE_ENV || "development";

module.exports = { stripe, dbUrl, apiBase, mode };
