# Lenskart storefront

Run the storefront and PostgreSQL from `code/app`.

```sh
docker compose up -d --build storefront
```

Open [the storefront](http://localhost:8000) or [the REST API docs](http://localhost:8000/api/docs). Compose seeds PostgreSQL before starting FastAPI, which serves the compiled Vite app and the cleaned catalog images. PostgreSQL data persists in the existing Compose volume.

## Google sign-in and credits

FastAPI reads `code/oauth/secret.json` through a Docker secret mount. The flow uses the configured `http://localhost:8000/callback` redirect URI. Visit the site using `localhost` to match that URI. If the Google consent screen is in testing mode, add the intended account to its test users. For another host or port, register the new callback with Google and set `APP_ORIGIN` and `STOREFRONT_PORT` to match.

The seeded owner starts as `owner@example.test` with 100,000 credits. Set `OWNER_EMAIL` and `OWNER_NAME` before seeding a fresh volume. For the existing volume, edit the placeholder email before signing in.

```sh
docker compose exec db psql -U glasses -d glasses
```

```sql
UPDATE users
SET email = 'your-google-address@gmail.com'
WHERE role = 'owner'
  AND email = 'owner@example.test'
  AND NOT EXISTS (SELECT 1 FROM google_identities WHERE user_id = users.id);
```

Use Gmail or Google Workspace for automatic linking to the seeded owner. Other shoppers can sign in with a verified Google account and receive 10,000 welcome credits once. The sign-in flow uses the verified Google subject for subsequent sessions. App credits are internal test units.

## Storefront pages

The home page features shopping ranges. The catalog lives at `/shop`, with search, filters, and pagination in the URL. Products, similar frames, comparison, bag, checkout, receipts, account, and agent setup each have their own route. Product cards also offer a quick preview. FastAPI serves the storefront on those paths so direct links and reloads work.

The assistant stays mounted across routes and keeps its conversation, draft, and open state in the current browser tab, scoped to the signed-in account or guest. Signed-in checkout receipts can be reopened from the account's recent orders.

## Shopping operations

| Operation | REST |
| --- | --- |
| Search frames and filter by category or availability | `GET /api/products` |
| Get personal recommendations | `GET /api/recommendations` |
| Find visually similar frames from other product families | `GET /api/products/{sku}/similar` |
| View a frame, its images, and variants | `GET /api/products/{sku}` |
| Compare two to four frames | `POST /api/compare` |
| View the current bag | `GET /api/cart` |
| Update several bag quantities together | `POST /api/tools/set_cart_items` with an `items` list of SKUs and quantities |
| Set a line item quantity, or remove it with zero | `PUT /api/cart/{sku}` with `{"quantity": 1}` |
| View the credit balance | `GET /api/wallet` |
| Review the bag and lens options | `GET /api/checkout` |
| Review and pay for the current bag | `POST /api/checkout/quote` and `POST /api/checkout` |
| Cancel checkout and keep the bag | `DELETE /api/checkout` or the `cancel_checkout` tool |
| Estimate delivery by PIN code | `GET /api/delivery-estimate?pin_code=560001` |
| Review and save agent-filled address and prescription forms | `GET /api/shopping-actions`, `GET /api/shopping-actions/{id}`, and `POST /api/shopping-actions/{id}/confirm` |
| Manage saved addresses and wearer prescriptions | `/api/profile/addresses` and `/api/profile/prescriptions` |
| View recent orders and individual receipts | `GET /api/orders` and `GET /api/orders/{order_id}` |
| View and adjust an individual SKU’s stock as the owner | `GET /api/inventory/{sku}` and `PUT /api/inventory/{sku}` |

The server defines and validates catalog, comparison, bag, and wallet operations in `backend/shop.py`. REST, MCP, and the browser tool manifest all use that implementation. React invokes those same operations through `/api/tools/{name}`. The browser tool adapter applies results to the visible search, product, comparison, bag, or account view, including when requests come from the in-page assistant.

Open **Agent shopping** in the storefront header to check browser tool availability, try a WebMCP search, copy the MCP URL, or manage an access token.

**MCP.** Connect an OAuth-capable Streamable HTTP client to `http://localhost:8000/mcp`. Catalog tools work anonymously. When the client first calls a tool that needs your account, it can discover OAuth, register as a public client, and open an authorization page. Approve access and sign in with Google. The browser returns to the client, which exchanges its authorization code using PKCE and retries the tool call. Access tokens expire after 24 hours. The client can start authorization again when a token expires.

Use `APP_ORIGIN/mcp` as the MCP URL, with the existing `APP_ORIGIN/callback` registered in Google. A remote MCP host needs to be able to reach that origin over HTTPS. Clients without OAuth can still get a manual 24-hour bearer token from **Agent shopping**. **Revoke all MCP access** invalidates active OAuth and manual tokens.

Google sign-in for MCP also signs you into the storefront in the browser that completes the flow. Open checkout in that browser using the configured Lenskart origin. A separate browser profile or in-app preview that does not share its cookies requires its own storefront sign-in.

Search, recommendations (including similar frames), product details, and comparisons supply an inline gallery of up to six frames in MCP Apps hosts. Use `show_catalog_photos` to display a different selection by SKU, including frames mentioned in earlier turns. The tool supplies photos to the gallery and gives the assistant product-page links for text replies. `get_product_details` also returns the primary photo as MCP image content.

**WebMCP.** For localhost, open `brave://flags/#enable-webmcp-testing` in Brave or `chrome://flags/#enable-webmcp-testing` in Chrome. Choose **Enabled**, relaunch, and reopen the storefront. Brave Leo lists the attached storefront tab under **Tools**. Use `@` to attach the tab if needed. Account tools become available after sign-in. [Brave Leo Website Tools help](https://support.brave.app/hc/en-us/articles/50132604817165-How-do-I-use-Website-Tools-in-Brave-Leo)

A public HTTPS deployment can register its own origin for the WebMCP Origin Trial where the browser supports it. A token issued for a different site does not enable WebMCP on localhost. [Chrome WebMCP Origin Trial](https://developer.chrome.com/blog/ai-webmcp-origin-trial)

Signed-in shoppers can save multiple delivery addresses and named prescriptions in their account or add them during checkout. Each pair can use a different wearer and lens option. Confirming checkout saves the selected details and the estimate with the order, debits app credits, and clears the bag in one transaction. Receipts and order history show the estimated delivery window.

Delivery estimates use the destination PIN code, lens preparation time, and weekdays. Set `STORE_DISPATCH_PIN` in `code/.env` to override the Bengaluru dispatch PIN (`560001`). The estimate runs locally without a carrier or paid service and is available through REST, MCP, WebMCP, and the shopping assistant. Checkout tools return saved address labels and city, plus wearer names and prescription readiness. Full saved addresses and prescription values are available in the signed-in storefront. Live shipment tracking is pending.

## Agent-assisted checkout

Start checkout from **Your bag** or ask the assistant to check out. Delivery, lenses, wearers, and final payment all live at `/checkout`. REST, MCP, WebMCP, and the assistant use the same current checkout. Use `get_checkout_options` to see saved details and `prepare_checkout` to open the current review with a total and estimate.

Each bag has one payable review. Reviewing updated choices replaces the previous quote. Bag changes, cancellation, and payment invalidate the active quote. Click **Cancel checkout** or say “cancel checkout” to return to the bag and clear the checkout. The shopper confirms the purchase using **Place order with credits** on the final review. The assistant can prepare and open that review. A successful payment plays a short chime and adds a receipt link and thank-you to the conversation.

Addresses and prescriptions are reusable saved details. The assistant can fill in an editable form with `draft_address` or `draft_prescription`. Check the form and click Save or say “save the address” or “save the prescription”.

## Inventory

Open **Manage inventory** from the owner’s account or **Manage stock** from a product page. Enter an on-hand count, an optional expected restock date, and a reason. The stock history lists quantity changes, including purchases. Demo opening quantities and restock dates are seeded once per SKU.

Catalog search, recommendations, and comparison alternatives accept `availability=in_stock`, `out_of_stock`, or `restocking`. The last option only matches sold-out frames with an upcoming or current restock estimate. The catalog, shopping assistant, MCP, and WebMCP share those filters.

A bag or checkout quote does not reserve inventory. When a shopper confirms, PostgreSQL locks the SKU rows, checks the quantities, and commits the stock movements, credit debit, and order together. If the stock is insufficient, the shopper can update their bag. Retrying the same confirmation returns the previous order.

## Recommendations and semantic search

**For you** and `recommend_for_you` rank candidates from several distinct styles in the shopper’s recent views and purchases. They reuse the visual neighbors, clusters, and attributes used for similar frames, exclude the source product families, and apply budget and stock filters. Guests and sparse histories receive clearly identified catalog picks. General personal-suggestion requests in chat open `/for-you`.

**Find similar** and the `recommend_similar` tool rank frames from different PKUs using the catalog's stored SigLIP-derived neighbors, their reverse links, and the visual clusters. The ranker also uses shared frame attributes and catalog text similarity. It excludes the source PKU, returns at most one frame per alternative PKU, and supports a credit limit. Product variants remain available on the frame detail view.

For natural-language search, click the sparkle next to the search field or send `mode=semantic` to `GET /api/products` or `search_products`. PostgreSQL ranks catalog text embeddings with cosine similarity and boosts keyword matches and attributes described in the query. Category, budget, and pagination apply to both search modes. Exact color, shape, construction, transparency, and thickness filters are available in search and recommendations. The response reports the mode actually used. Exact SKU lookups, incomplete indexes, and embedding-provider errors use keyword search.

The Docker database uses PostgreSQL 17 with pgvector. Build the semantic index after seeding or after refreshing catalog descriptions.

```sh
docker compose exec -T storefront python -m catalog_embeddings
```

The refresh calls OpenAI with public catalog tags only, stores 512-dimensional vectors, and updates changed records in resumable batches. Semantic queries send the search phrase to OpenAI. Recommendation lookups use stored signals, so they work without a provider call.

## Ask Lenskart

Ask Lenskart starts in Full screen. The conversation shows frame results and opens try-on, the bag, and checkout inline. Compact mode shows the composer and shopping shortcuts alongside the storefront. The mode selector saves a signed-in shopper’s preference to their account, or saves a guest’s preference in the browser. Voice mode takes spoken requests and confirmations and reads its replies aloud. The shopper uses the same final payment button in every mode. Microphone access requires localhost or HTTPS. The suggested actions can search, compare, or help you prepare a try-on photo. The assistant uses the same catalog, comparison, bag, wallet, and checkout review operations as REST, MCP, and WebMCP. It uses the numbered cards shown in the conversation to resolve requests such as “the first and fifth.” The assistant can add exact selections to the bag and carry the shopper’s delivery and lens choices into checkout. Showing the bag opens the bag page. Checkout requires explicit payment confirmation.

Ask Lenskart handles eyewear and shopping at this storefront. Typed and transcribed turns share a scope check before shopping tools run. A request that combines shopping and unrelated tasks is redirected to shopping. Free-form replies also pass a scope check before they are shown or read aloud.

Compose reads `OPENAI_API_KEY` from `code/.env` on the server. Text uses `gpt-5.4-mini` by default (override with `OPENAI_MODEL`), and recorded clips use `gpt-4o-mini-transcribe`. The browser sends the current search and frame context when the shopper submits a request. Signed-in shoppers' recent views and purchases help personalize responses. Chat stays in the current tab. **New chat** clears the saved conversation and draft. Voice clips are forwarded for transcription without being saved by the storefront.

Sign in and open **Your account** to upload, replace, or remove a private try-on photo. Photos are stored in PostgreSQL, served only to the signed-in owner, and kept separate from chat and transcription. Preparing the portrait sends the shopper’s source image to the OpenAI image edit API once to create a straight-on studio headshot. Local MediaPipe checks the pose and finds the eyes for frame alignment. PostgreSQL keeps the original and the finished portrait. Reuploading the exact same photo reuses its current AI edit. Existing photos can be upgraded from the account page. Replacing or removing the saved photo also replaces or removes the prepared portrait.

## Virtual try-on pilot

Open `/try-on` with a prepared portrait or click **Try on** on eyeglasses with a front photo. Sunglasses try-on is unavailable. SKUs 7, 9, and 26 have hand-prepared sample cutouts. Other frames use their catalog front photo to extract the rims and lens areas on demand. The storefront caches those cutouts by photo revision. If it cannot isolate a frame cleanly, it shows the product image and a reason. Each preview uses the same centered, leveled portrait against a solid white background. The selected frame is eye-aligned with short temple arms, soft contact shadows, and lens tint where applicable. The app removes the old portrait background locally, including for saved headshots, and refines rims against the local catalog backdrop before compositing. Catalog images support an approximate visual scale. The face landmark model downloads when building the Docker image. Set `OPENAI_PORTRAIT_MODEL` in `code/.env` to override the default `gpt-image-2.6-flare`. OpenAI bills the portrait edit. Frame previews run locally against the saved portrait without additional image API calls.

The signed-in `try_on_frames` tool accepts one to four SKUs through REST, MCP, WebMCP, and the assistant. MCP Apps clients render the shopper’s try-on previews inline using the saved portrait for the account connected via MCP. The rendered previews travel in the gallery’s tool metadata. The private storefront comparison link is available for portrait setup and clients without inline UI. A signed-in storefront session serves the storefront portrait and preview images. Replacing a frame does not rerun portrait preparation.

## Database only

```sh
docker compose up -d db
docker compose run --build --rm seed
```

The seed imports the read-only SQLite snapshot once. It preserves the catalog tables and cluster-profile view, prices variants within 1% of their PKU base price with a maximum 100-credit spread, and creates 1,000 demo users and one owner. PostgreSQL is available locally on port `5433`. Set `POSTGRES_PORT` to change it and `POSTGRES_PASSWORD` before initializing a new local volume to override the development password.

## Frontend development

To use Vite hot reload, run the Docker storefront on port 8000 while keeping the browser origin on 5173.

```sh
APP_ORIGIN=http://localhost:5173 docker compose up -d --build storefront
cd frontend
npm ci
npm run dev
```

Browse the development site at `http://localhost:5173`. Vite proxies the API, images, OAuth callback, MCP endpoint, and OAuth discovery to port 8000. Use the configured `APP_ORIGIN` for full MCP OAuth flows. Run `docker compose up -d storefront` from `code/app` after stopping Vite to restore the default Docker-only port.
