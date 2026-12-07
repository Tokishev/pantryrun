# Database

PantryRun keeps everything in one SQLite file: the shop's data and the analytics events waiting to go to Amplitude. Tables are defined in `app/models.py` and created on startup; the connection is set up in `app/db.py`.

| Where | File |
| --- | --- |
| Local | `./pantryrun.db` (Git ignores it) |
| Hosted demo | `/data/pantryrun.db` on the Fly volume |
| Tests | In memory, new for every test |

## Why a database, and what Amplitude sees

The database runs the shop; Amplitude analyses it. The app reads the database on every request: to check a password, keep a guest's cart, know which slots are full, stop a double-clicked order, apply a reward once, and work out segments. Amplitude can't do any of this: the app never reads from it, data takes time to appear there, and it must never hold emails, passwords or addresses.

**Amplitude never connects to this database.** It receives two streams:

- **Server events and user properties:** copies of `analytics_outbox` rows, sent by the event sender. Each holds only the fields in the [tracking plan](TRACKING_PLAN.md), such as `order_id`, revenue and `segments`.
- **Browser events, replays and survey answers:** sent straight from `analytics.js`, without touching the database.

Everything else stays in the app: emails, password hashes, delivery addresses, carts, slot capacity, and the tables themselves. No warehouse import is needed, because the app is the only source of orders and sends every event as it happens.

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

`analytics_outbox` stands alone: it refers to members by their loyalty ID (`user_id`), not by a foreign key, because it holds exactly what Amplitude receives.

## The tables

| Table | One row is | Written by | Worth knowing |
| --- | --- | --- | --- |
| `customers` | A PantryRun Perks member | Sign-up | `loyalty_id` is `pr_` plus 12 hex characters. Stores email and an Argon2 password hash; no name or phone. 10% get `holdout_group` = true. |
| `products` | A catalog item | `make seed` | 40 products in five categories. `PantryRun Essentials` is the store brand. |
| `cart_items` | One product line in a cart | Add to cart, cart updates | Keyed by `cart_id` from the session cookie, not a customer, so a guest's cart survives sign-up. One row per product per cart. Deleted when the order is placed. |
| `delivery_slots` | A 2-hour window on one day | `make seed` | 4 windows a day for 7 days, 20 orders each. Today's are set to full: the planted flaw. `booked` goes up by one per order. |
| `orders` | A placed order | Place order | `checkout_token` is unique, so a double-click can't create two orders. Stores subtotal, delivery fee, discount and total. The delivery address is fake test data. Guest orders have no `customer_id` and `is_guest` = true; sign-up fills in `customer_id` for the guest orders made in that browser session (`is_guest` stays true, so they never earn a reward). |
| `order_items` | One product line in an order | Place order | Keeps the price paid, so later price changes don't rewrite history. |
| `discounts` | A reward for a later order | Place order (`source` = `basket`), a 5-star rating's claim (`survey`) | At most one of each per member order: `order_id` + `source` is unique. `category` is the segment the basket matched, or `general` (the survey reward is always `general`, 10% off). Rows from before `order_id` existed have none. Used when `redeemed_at` is set. |
| `customer_segments` | A segment a member holds now | Place order, `make segments` | Rows are added and removed as segments change, so the table shows current segments only. Rules: [SEGMENTS.md](SEGMENTS.md). |
| `analytics_outbox` | One Amplitude event or Identify to send | Sign-up, sign-in, place order, reward claimed, `make segments` | Written in the same transaction as the change it describes. `status` goes `pending` → `sending` → `sent`, or `failed` after 10 tries. Sent rows are kept. See [ARCHITECTURE.md](ARCHITECTURE.md#the-outbox). |

## Conventions

- **Money is whole cents** (`price_cents`, `total_cents`), so totals never pick up rounding errors. Only `analytics_outbox.revenue` is dollars, because that's what Amplitude expects.
- **Times are UTC** without a timezone attached, because SQLite stores none.
- **Foreign keys are enforced** and **WAL mode** is on, so pages can read while the event sender writes. Both are set on every connection in `app/db.py`.
- **No migration tool.** Missing tables are created on startup, and `upgrade()` in `app/db.py` reshapes tables an earlier version made (tested in `tests/test_db_upgrade.py`). For a local throwaway database it's simpler to delete `pantryrun.db` and run `make seed`.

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
