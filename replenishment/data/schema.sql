-- Existing OpenBoxes tables (reduced to the columns this workflow uses)
CREATE TABLE location (id TEXT PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE product (
    id TEXT PRIMARY KEY, product_code TEXT NOT NULL UNIQUE, name TEXT NOT NULL,
    category TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1);
CREATE TABLE user (id TEXT PRIMARY KEY, username TEXT NOT NULL UNIQUE);
CREATE TABLE user_role (
    user_id TEXT NOT NULL REFERENCES user(id), role TEXT NOT NULL, PRIMARY KEY (user_id, role));
CREATE TABLE requisition (
    id TEXT PRIMARY KEY, request_number TEXT NOT NULL, status TEXT NOT NULL,
    origin_id TEXT NOT NULL REFERENCES location(id),
    destination_id TEXT NOT NULL REFERENCES location(id), date_issued TEXT);
CREATE TABLE requisition_item (
    id TEXT PRIMARY KEY, requisition_id TEXT NOT NULL REFERENCES requisition(id),
    product_id TEXT NOT NULL REFERENCES product(id), quantity INTEGER NOT NULL,
    quantity_picked INTEGER, status TEXT NOT NULL DEFAULT 'ORIGINAL', pick_reason_code TEXT);
CREATE TABLE product_availability (
    id TEXT PRIMARY KEY, product_id TEXT NOT NULL REFERENCES product(id),
    location_id TEXT NOT NULL REFERENCES location(id), lot_number TEXT, expiration_date TEXT,
    quantity_available_to_promise INTEGER NOT NULL);
CREATE INDEX idx_availability ON product_availability (location_id, product_id);

-- The quantity_demand CASE is copied from OpenBoxes product-demand-view.sql, commit c44432c
CREATE VIEW product_demand AS
SELECT request_item_id, product_id, origin_id, destination_id, date_issued,
       quantity_requested, quantity_picked, reason_code_classification,
       CASE
           WHEN request_item_status = 'SUBSTITUTION' THEN quantity_requested
           WHEN quantity_picked > quantity_requested THEN quantity_picked
           WHEN quantity_picked < quantity_requested
                AND reason_code_classification IN (NULL, 'INSUFFICIENT_QUANTITY_AVAILABLE')
               THEN quantity_requested
           WHEN quantity_picked < quantity_requested
                AND reason_code_classification IN ('CLINICAL_JUDGMENT') THEN quantity_picked
           ELSE quantity_requested
       END AS quantity_demand
FROM (SELECT i.id AS request_item_id, i.product_id, r.origin_id, r.destination_id, r.date_issued,
             i.quantity AS quantity_requested, IFNULL(i.quantity_picked, 0) AS quantity_picked,
             i.status AS request_item_status,
             CASE WHEN i.pick_reason_code IN
                       ('STOCKOUT', 'LOW_STOCK', 'COULD_NOT_LOCATE', 'BACKORDER')
                      THEN 'INSUFFICIENT_QUANTITY_AVAILABLE'
                  WHEN i.pick_reason_code IS NOT NULL THEN 'CLINICAL_JUDGMENT'
             END AS reason_code_classification
      FROM requisition_item i JOIN requisition r ON r.id = i.requisition_id
      WHERE r.status = 'ISSUED');
CREATE TABLE product_demand_details (
    request_item_id TEXT, product_id TEXT, origin_id TEXT, destination_id TEXT, date_issued TEXT,
    quantity_requested INTEGER, quantity_picked INTEGER, reason_code_classification TEXT,
    quantity_demand INTEGER);
CREATE INDEX idx_demand ON product_demand_details (origin_id, product_id, date_issued);

-- New tables (Assignment 2, Section 3.1)
CREATE TABLE forecast_model_version (
    id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE, backtest_wape REAL, baseline_wape REAL,
    tested_at TEXT, is_active INTEGER NOT NULL DEFAULT 0);
CREATE TABLE forecast_run_log (
    id TEXT PRIMARY KEY, model_version_id TEXT REFERENCES forecast_model_version(id),
    location_id TEXT NOT NULL REFERENCES location(id),
    started_at TEXT NOT NULL, finished_at TEXT,
    status TEXT NOT NULL CHECK (status IN ('RUNNING', 'SUCCESS', 'PARTIAL', 'FAILED')),
    items_processed INTEGER NOT NULL DEFAULT 0, items_failed INTEGER NOT NULL DEFAULT 0,
    error_message TEXT);
CREATE TABLE demand_forecast (
    id TEXT PRIMARY KEY, product_id TEXT NOT NULL REFERENCES product(id),
    location_id TEXT NOT NULL REFERENCES location(id),
    model_version_id TEXT NOT NULL REFERENCES forecast_model_version(id),
    run_id TEXT NOT NULL REFERENCES forecast_run_log(id),
    horizon_days INTEGER NOT NULL, demand_class TEXT NOT NULL,
    method TEXT NOT NULL CHECK (method IN ('MODEL', 'AVERAGE')),
    quantity_forecast REAL, lower_80 REAL, upper_80 REAL, confidence_score REAL,
    validation_flags TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL, expires_at TEXT NOT NULL, date_created TEXT NOT NULL);
CREATE INDEX idx_forecast ON demand_forecast (location_id, product_id, date_created);
CREATE TABLE forecast_review (
    id TEXT PRIMARY KEY, demand_forecast_id TEXT NOT NULL REFERENCES demand_forecast(id),
    reviewer_id TEXT NOT NULL REFERENCES user(id),
    action TEXT NOT NULL CHECK (action IN ('ACCEPT', 'EDIT', 'REJECT', 'REGENERATE')),
    quantity_final REAL, reason_code TEXT, comment TEXT, useful INTEGER,
    reviewed_at TEXT NOT NULL);

-- Existing table with the two new columns at the end
CREATE TABLE inventory_level (
    id TEXT PRIMARY KEY, location_id TEXT NOT NULL REFERENCES location(id),
    product_id TEXT NOT NULL REFERENCES product(id),
    min_quantity INTEGER, reorder_quantity INTEGER, max_quantity INTEGER,
    expected_lead_time_days INTEGER NOT NULL DEFAULT 30,
    replenishment_period_days INTEGER NOT NULL DEFAULT 60,
    forecast_mode TEXT NOT NULL DEFAULT 'AVERAGE'
        CHECK (forecast_mode IN ('AVERAGE', 'AI_ASSISTED')),
    last_forecast_id TEXT REFERENCES demand_forecast(id),
    UNIQUE (location_id, product_id));
