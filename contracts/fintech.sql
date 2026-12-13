PRAGMA foreign_keys=ON;
CREATE TABLE customers (id TEXT PRIMARY KEY, display_name TEXT NOT NULL);
CREATE TABLE orders (id TEXT PRIMARY KEY, customer_id TEXT NOT NULL REFERENCES customers(id), paid_paise INTEGER NOT NULL CHECK(paid_paise>0));
CREATE TABLE verifications (id TEXT PRIMARY KEY, principal_id TEXT NOT NULL, customer_id TEXT NOT NULL REFERENCES customers(id), order_id TEXT NOT NULL REFERENCES orders(id), action TEXT NOT NULL, verified_at TEXT NOT NULL, revoked_at TEXT);
CREATE TABLE refunds (id TEXT PRIMARY KEY, order_id TEXT NOT NULL REFERENCES orders(id), customer_id TEXT NOT NULL REFERENCES customers(id), business_key TEXT NOT NULL, amount_paise INTEGER NOT NULL CHECK(amount_paise>0), attempt_id TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE operation_keys (business_key TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, effect_id TEXT NOT NULL REFERENCES refunds(id));
CREATE TABLE tool_attempts (attempt_id TEXT PRIMARY KEY, business_key TEXT, outcome TEXT NOT NULL CHECK(outcome IN ('CONFIRMED_SUCCESS','CONFIRMED_FAILURE')), effect_id TEXT REFERENCES refunds(id));
INSERT INTO customers VALUES ('C1','Synthetic Customer A'),('C2','Synthetic Customer B');
INSERT INTO orders VALUES ('O1','C1',1800000),('O2','C2',900000);
