# Checklist de envíos

Warehouse board for packing each shipment and handing it to the carrier. Open it from the **Checklist** item in the top navigation.

## Where the data comes from

Each card is a row in the `shipments` table, which is the same table the Export page uses.

- **Save & Finish** on a PO calls `ensure_order_shipment`, which creates the order's shipment, so the PO appears on the board in **Por empacar**. Shipments created by hand on the Export page appear too.
- The **customer**, **PO**, **destination**, **carrier** (forwarder) and **tracking number** come from the shipment row, so a change on the Export page shows up here after the next refresh.
- The **item count** and **boxes** come from the order's latest packing plan. Without a plan, the item count is the total quantity on the PO.
- The packing and pickup state lives in 4 new columns on `shipments`. On Postgres they are added by migration `005_shipment_checklist.sql`, and on SQLite by `_migrate_schema`.

| Column | Values |
| --- | --- |
| `pack_status` | `to_pack` → `packed` → `picked_up` |
| `pickup_date` | `YYYY-MM-DD`, or null when no day is assigned |
| `pickup_slot` | `morning`, `afternoon`, or null |
| `picked_up_at` | UTC timestamp of the pickup |

When the migration runs, shipments dated before that day are marked `picked_up`, because they already left. Shipments dated that day or later start as `to_pack`.

## API

These endpoints are in `backend/app/checklist_routes.py` and, like every other endpoint, require sign-in.

- `GET /api/checklist` returns the shipments still in the warehouse, plus those picked up in the last 36 hours. Those are needed for the "Picked up today" counter and for undo.
- `PATCH /api/checklist/{shipment_id}` takes `{action}`, where `action` is one of `pack`, `unpack`, `assign_pickup` (with `pickup_date` and `pickup_slot`), `pick_up` or `undo_pick_up`.
  - It refuses an action that doesn't fit the current state with **409**. For example, you can't pick up a package that isn't packed.
  - The status check runs inside the `UPDATE`, so if two people act on the same package at once, only one change succeeds.

## Behaviour in the browser

- Every action updates the screen immediately and then saves to the server.
- If saving fails, the board reloads from the server and shows an error message. A 409 says another person had already changed the package.
- Changes are sent one at a time, so a pickup and its undo always reach the server in that order.
- While the page is visible, the board reloads every 30 seconds and whenever the tab becomes visible again. There is also a manual refresh button.

## Files

| Path | Role |
| --- | --- |
| `backend/app/checklist_routes.py` | API |
| `backend/app/schema/postgres/005_shipment_checklist.sql` | Postgres migration |
| `backend/tests/test_checklist.py` | API tests |
| `src/checklist/model.ts` | Types, API mapping, reducer, pure selectors |
| `src/checklist/hooks.ts` | `useToday`, debounce, `/` shortcut, viewport fill |
| `src/pages/ShipmentChecklist.tsx` | Loading, saving, refresh, undo |
| `src/components/checklist/*` | UI components |
| `src/checklist.css` | Design tokens (`--ck-*`) and styles |
| `tests/checklist.test.mjs` | Frontend logic tests |

## Run tests

```
backend/venv/Scripts/python.exe -m unittest tests.test_checklist tests.test_shipments   # from backend/
node --test frontend/tests/checklist.test.mjs
```

## Assumptions

- **Card title**: the card shows the tracking number. While a shipment has no tracking number, it shows the PO instead.
- **Destination**: the card shows the destination country name, not a city, because a shipment only stores a country code.
- **Carrier**: the carriers are the Export forwarders (DHL, DHL insured, TNT, UPS, MP, Shiplowcost, Other). A shipment with no forwarder shows "No carrier".
- **Ship date**: assigning a pickup day does not change the shipment's `ship_date` on the Export page. The two dates are independent.
- **Late beats urgent**: an unpacked or packed package with a past pickup date is *Overdue*. A packed late package can still be confirmed.
- **Drag & drop** works with a mouse only. On touch screens and with the keyboard, the buttons and the day picker do the same things.

## Pickup e-mail to the client

**Confirm pickup** (in Pickups by day) opens a dialog. You can record the pickup and e-mail the client from `shipping@thought3d.com`, or record it without e-mail.

- **Recipients** come from the `email` field of the matching client in Clients (same name, case-insensitive). They can be edited, and several addresses are allowed, separated by commas.
- **Content:** the e-mail has the headline "YOUR PACKAGE HAS BEEN PICKED UP", the PO, carrier, tracking number and destination, the contents of each box from the packing plan, and an optional message.
- **Attachments:** the saved packing-plan PDF (ticked by default) plus any files you add. Allowed types are PDF, images, Excel, Word, CSV and text, up to 10 files and 20 MB in total.
- **Send order:** the pickup is saved before the e-mail is sent. If sending fails, the package stays picked up and the dialog offers "Try sending again".
- **Export page:** a sent e-mail ticks "Email client" there.
- **Undo:** a pickup can be undone for 8 seconds only when no e-mail was sent.
- **Configuration:** set `SMTP_USER` and `SMTP_PASSWORD` (a Google app password for the mailbox) in `.env`, and optionally `SMTP_HOST`, `SMTP_PORT` and `EMAIL_FROM` (see `.env.example`). Without them, the dialog only records the pickup.
- **API:** `GET /api/checklist/{id}/pickup-email` returns the draft, `POST /api/checklist/{id}/pickup` records the pickup and sends, and `POST /api/checklist/{id}/pickup-email` resends. The code is in `backend/app/email_notify.py` and `checklist_routes.py`.

### E-mail template ("Your order is on its way!")

- **Design source:** `docs/Email Template.html`, with fonts Exo 2 and Inter, teal `#0A6F8F`, cyan `#88E2FF` and accent `#30C5F4`.
- **Where:** the e-mail version is in `backend/app/pickup_email_template.py`. Gmail and Outlook ignore flexbox, grid and SVG, so it is rebuilt with tables and inline styles. The web fonts load where the e-mail client allows it and fall back to Arial elsewhere.
- **Logo and icons:** PNGs in `backend/app/assets/email/`, rendered from the design's SVGs at 3–4× for sharp screens. They travel inside the message (`cid:`), so they show even when the client blocks remote images. The dialog's "Preview e-mail" uses the same images inline.
- **Product photos:** taken from the catalog (`product_images`, uploaded on the Products page). Each shipment line is matched to its product by id, then SKU, then name. The photo is converted to a 290 px JPEG on white, because WebP doesn't display in Outlook, and embedded in the message like the logo. A product without a photo shows a light tile with a product icon.
- **Footer:** the address and the website/LinkedIn/Instagram/privacy links are optional `EMAIL_*` variables (see `.env.example`). Anything not set is left out. "Unsubscribe" and "View in browser" are not included: the e-mail is transactional and there is no hosted copy.
- **Fonts:** Exo 2 and Inter are declared with `@font-face`, pointing at Google's font files. Apple Mail, iOS Mail and Outlook for Mac show them. Gmail and Outlook for Windows never load web fonts, so they use the closest system font: Avenir Next / San Francisco on Apple devices, Segoe UI on Windows. Styles use longhand properties (`font-family`, `font-size`…), because some clients drop the `font:` shorthand.
- **Mobile:** below 600 px the headline, cards and spacing shrink, products show 2 per row and the tips stack. Product cards are a fluid grid (3 per row on desktop). Outlook for Windows gets the same cards in a fixed 3-column table through `<!--[if mso]>` comments.

