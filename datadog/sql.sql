CREATE TABLE datadog_cost (
    id BIGSERIAL PRIMARY KEY,
    reference_date DATE NOT NULL,
    total_cost NUMERIC(12, 4),
    product_name VARCHAR(255),
    charge_type VARCHAR(100),
    cost NUMERIC(12, 4),
    collected_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);