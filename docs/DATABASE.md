# Database

PantryRun keeps everything in one SQLite database file: the shop's data, and the analytics events waiting to be sent to Amplitude. The tables are defined in `app/models.py` and created when the app starts; the connection is set up in `app/db.py`.

| Where | File |
| --- | --- |
| Local | `./pantryrun.db` (Git ignores it) |
| Hosted demo | `/data/pantryrun.db` on the Fly volume |
| Tests | In memory, a fresh one for every test |

## Why a database, and what Amplitude sees

The database runs the shop; Amplitude analyses it. The app reads the database on every request: to check a password, keep a guest's cart, know which slots are full, stop a double-clicked order, apply a reward only once, and work out segments. Amplitude can't do any of this. The app never reads from Amplitude, data takes a little time to appear there, and it must never hold emails, passwords or addresses.

**Amplitude never connects to this database.** It receives data in two ways:

- **Server events and user properties:** copies of the rows in `analytics_outbox`, sent by the event sender. Each holds only the fields in the [tracking plan](TRACKING_PLAN.md), such as `order_id`, revenue and `segments`.
- **Browser events, replays and survey answers:** sent straight from the browser by `analytics.js`, without touching the database.

Everything else stays in the app: emails, password hashes, delivery addresses, carts, slot capacity, and the tables themselves. There's no need to import data from a data warehouse either, because the app is the only source of orders and sends every event as it happens.

## How the tables connect

```mermaid
%%{init: {"themeVariables": {"fontSize": "18px"}}}%%
erDiagram
    customers ||--o{ orders : "places"
    customers ||--o{ discounts : "is given"
    customers ||--o{ customer_segments : "holds"
    orders ||--|{ order_items : "contains"
    products ||--o{ order_items : "sold as"
    products ||--o{ cart_items : "added as"
    delivery_slots ||--o{ orders : "delivers"
    discounts |o--o| orders : "redeemed on"

    customers {
        int id PK
        string loyalty_id "Amplitude user ID"
        string email "never sent to Amplitude"
        bool holdout_group
    }
    products {
        int id PK
        string name
        string category
        string brand
        int price_cents
        bool is_organic
    }
    cart_items {
        int id PK
        string cart_id "from the session cookie"
        int product_id FK
        int quantity
    }
    delivery_slots {
        int id PK
        date slot_date
        string slot_window
        int capacity
        int booked
    }
    orders {
        int id PK
        string checkout_token "one per cart"
        int customer_id FK "empty for a guest order"
        bool is_guest "placed without an account"
        int slot_id FK
        int discount_id FK "optional"
        int total_cents
    }
    order_items {
        int id PK
        int order_id FK
        int product_id FK
        int quantity
        int unit_price_cents
    }
    discounts {
        int id PK
        string code
        int customer_id FK
        int order_id FK "the order that earned it"
        string category
        int percent_off
        datetime redeemed_at "empty until used"
    }
    customer_segments {
        int id PK
        int customer_id FK
        string segment
    }
    analytics_outbox {
        int id PK
        string insert_id "dedup key"
        string event_type
        string user_id
        string status
    }
```

`analytics_outbox` isn't linked to the other tables: it refers to members by their loyalty ID (`user_id`) rather than a database link, because it holds exactly what Amplitude receives.

## The tables

| Table | Each row is | Written when | Worth knowing |
| --- | --- | --- | --- |
| `customers` | A PantryRun Perks member | A shopper signs up | `loyalty_id` is `pr_` plus 12 hex characters. Stores the email and a hashed password (Argon2), but no name or phone. 10% of members get `holdout_group` = true. |
| `products` | A catalog item | `make seed` runs | 40 products in five categories. `PantryRun Essentials` is the store brand. |
| `cart_items` | One product line in a cart | A product is added or the cart changes | Belongs to a `cart_id` from the session cookie, not to a customer, so a guest's cart survives sign-up. One row per product per cart. Deleted when the order is placed. |
| `delivery_slots` | A 2-hour window on one day | `make seed` runs | 4 windows a day for 7 days, 20 orders each. Today's slots are seeded as full on purpose, as the problem for the analysis to find. `booked` goes up by one with each order. |
| `orders` | A placed order | An order is placed | `checkout_token` is unique, so a double click can't create two orders. Stores subtotal, delivery fee, discount and total. The delivery address is fake test data. Guest orders have no `customer_id` and `is_guest` = true; sign-up fills in `customer_id` for the guest orders made in that browser session (`is_guest` stays true, so they never earn a reward). |
| `order_items` | One product line in an order | An order is placed | Keeps the price paid, so later price changes don't rewrite history. |
| `discounts` | A reward for a later order | A member order is placed (`source` = `basket`), or a 5-star reward is claimed (`survey`) | At most one of each kind per member order: `order_id` + `source` is unique. `category` is the segment the basket matched, or `general` (the survey reward is always `general`, 10% off). Older rows, from before `order_id` was added, have none. `redeemed_at` is filled in when the reward is used. |
| `customer_segments` | A segment a member holds now | An order is placed, or `make segments` runs | Rows are added and removed as segments change, so the table shows current segments only. Rules: [SEGMENTS.md](SEGMENTS.md). |
| `analytics_outbox` | One Amplitude event or Identify to send | Sign-up, login, an order, a reward claim, or `make segments` | Written in the same transaction as the change it describes. `status` goes `pending` → `sending` → `sent`, or `failed` after 10 tries. Sent rows are kept. See [ARCHITECTURE.md](ARCHITECTURE.md#the-outbox). |

## Conventions

- **Money is stored in whole cents** (`price_cents`, `total_cents`), so totals never pick up rounding errors. Only `analytics_outbox.revenue` is in dollars, because that's what Amplitude expects.
- **Times are in UTC**, stored without a timezone because SQLite doesn't keep one.
- **Links between tables are enforced** (foreign keys), and **WAL mode** is on, which lets pages read while the event sender writes. Both are set on every connection in `app/db.py`.
- **Changing the tables.** There's no migration tool. Missing tables are created at startup, and `upgrade()` in `app/db.py` updates tables made by an earlier version of the app, such as the demo's (tested in `tests/test_db_upgrade.py`). For a local database it's simpler to delete `pantryrun.db` and run `make seed`.

## Looking inside

```bash
sqlite3 pantryrun.db
```

```sql
-- Events still waiting to be sent, or that failed
SELECT event_type, status, attempts, last_error FROM analytics_outbox WHERE status != 'sent';

-- Slot availability
SELECT slot_date, slot_window, booked, capacity FROM delivery_slots ORDER BY slot_date, slot_window;

-- Segments per member
SELECT c.loyalty_id, s.segment FROM customer_segments s JOIN customers c ON c.id = s.customer_id;
```
