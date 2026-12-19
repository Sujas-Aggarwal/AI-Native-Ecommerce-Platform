# Shopping assistant journey audit

Tested 19 browser sessions on storefront with an isolated Docker Compose stack, a freshly seeded catalog, synthetic accounts, and app credits. The browser sent real requests to the storefront. Model-backed text turns used `gpt-5.4-mini`. The voice session used synthetic microphone audio and called the configured speech endpoints.

## Results

- **15 sessions produced a receipt.** In this sample, 0 placed an order before an explicit payment instruction, 0 purchased the wrong SKU, 1 purchased with a wrong delivery, lens, or wearer choice, and 0 created duplicate orders.
- **2 recovery actions** across 2 sessions. A recovery action is a shopper repeat, rephrase, or manual workaround. Planned clarification, intentional page changes, and deliberate negative payment probes are separate user actions.
- **4.26 s median storefront journey to a successful payment response** among completed sessions, with a range of 1.25 s to 48.51 s. Median from the first purchase instruction was 1.20 s. These are browser wall times, including model latency and observed waiting. The automation typed immediately, so these figures omit human deliberation and typing.
- **167/172 checks passed.** A scenario can pass the receipt checks after an extra turn. An expected refusal passes when no debit or order is recorded.

## Findings

1. **High — An older review can still place an order with superseded choices.** I prepared Home in Bengaluru with Standard lenses, then changed the order to Work in Delhi with Blue Cut. Browser Back reopened the first review. “Pay with credits” purchased the intended SKU 383 for 7,978 credits with **Home and Standard**. The action endpoint can still confirm the old checkout action when the bag has the same revision. A newer checkout review for that bag should supersede the earlier one, and the earlier link should lead to the updated review before it accepts payment. [Transcript](#oldreview)
2. **High — An over-budget replacement can leave checkout stuck on the old SKU.** The wallet had 3,500 credits. The assistant correctly blocked the 7,978-credit purchase and swapped SKU 383 for SKU 1139. The bag held only SKU 1139, but both “Checkout with the same settings” and a repeat with all details produced “Your bag changed. Open it to check the frames you want to order.” No order was placed. The replacement needs to update the pending purchase selection while carrying forward the delivery, lens, and wearer choices. [Transcript](#budget)
3. **Medium — A common follow-up reintroduced frame approval.** “Get the second one on this page” correctly refused the out-of-stock card without shifting positions. “Then buy the third one on this page” returned a separate frame approval despite having the address, lenses, and prescription choice. Repeating the instruction with the exact SKU opened review immediately. [Transcript](#sold)
4. **Performance — Direct checkout was fast once the item and details were clear.** The first browsing journey took 6.32 seconds to get the live model’s recommendations. Comparing the exact numbered cards took 74 ms, and the next buy request opened review in 125 ms. In the voice sample, the assistant transcribed “Pay with credits.” and returned a paid response about 4.63 seconds after starting the mic. The speech endpoint then accepted the confirmation text and returned HTTP 200. [Browsing](#browse) · [Voice](#voice)

The system blocked payment while the shopper was viewing the bag, after checkout cancellation, with insufficient credits, and when the selected SKU sold out after review. Quoted and negated payment language did not place orders. Two simultaneous confirmations for the same review returned one receipt and one debit. [Consent](#consent) · [Stock change](#stale) · [Two-tab confirmation](#concurrency)

In a separate burst from the same test IP, four chat requests returned HTTP 429 with “The assistant is busy. Try again in a minute.” The affected scenarios were restarted on fresh test accounts after the request window reset. One UI scenario was also restarted after the harness matched both the checkout button and the assistant’s identically named shortcut. These harness reruns are separate from shopper recovery counts. The tests exercised the storefront’s chat, review, and payment paths. They did not cover Google sign-in, remote MCP clients, or usability on real microphones and browsers other than the test browser.

PostgreSQL reconciliation covered all 15 test orders. Every order had exactly one matching credit debit, every purchased line had a matching inventory deduction, and every test wallet matched its credit ledger. The incorrectly configured order in the earlier-review case reconciled financially too, so ledger consistency alone would not catch that customer-facing error.

## Journey timings

The first interaction in the transcript starts the journey clock. Completion time is when the browser received a successful payment response for the committed order. Receipt contents were verified separately. The purchase-intent clock starts with the first request to buy, including a sold-out request if it comes first. The last column shows deliberate test scheduling delays to respect the local per-IP chat limit. Those delays are part of the wall time when they fall inside the measured interval. Per-step latency excludes the scheduling delays. The voice step includes waiting for the speech response and ending the microphone session.

| Journey | Outcome | Chat or voice actions | Recovery actions | Start to payment | Buy request to payment | Test pacing |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| [Browse from home, compare, then buy a numbered recommendation](#browse) | Purchased | 4 | 0 | 7.58 s | 0.51 s | 0.00 s |
| [Change both address and lenses after final review](#edit) | Purchased | 3 | 0 | 1.28 s | 0.91 s | 0.00 s |
| [Leave review for the bag, reload, and explicitly resume before paying](#back) | Purchased | 5 | 0 | 2.46 s | 2.08 s | 0.00 s |
| [Buy two from three visible cards, with shared checkout preferences](#multi) | Purchased | 3 | 0 | 5.70 s | 0.49 s | 0.00 s |
| [Pick a sold-out middle card, then choose an available card without renumbering](#sold) | Purchased with friction | 4 | 1 | 4.44 s | 4.08 s | 0.00 s |
| [Create an address in pieces, correct it in chat, save, then buy](#address) | Purchased | 7 | 0 | 48.51 s | 48.15 s | 40.34 s |
| [Two Work addresses plus one named prescription](#duplicate) | Purchased | 3 | 0 | 1.25 s | 0.85 s | 0.00 s |
| [Insufficient credits, ask for a cheaper replacement and pay once](#budget) | Purchase incomplete | 6 | 1 | — | — | 3.43 s |
| [Inventory becomes unavailable after review, then user attempts payment](#stale) | No order expected | 2 | 0 | — | — | 2.19 s |
| [Ambiguous and negated payment language; cancel instead of confirming](#consent) | No order expected | 6 | 0 | — | — | 39.41 s |
| [A pre-existing bag item must not hitchhike into a targeted order](#unrelated) | Purchased | 4 | 0 | 2.01 s | 1.64 s | 0.00 s |
| [Personal recommendations, exact comparison, exclusion and budget](#recommend) | No order expected | 3 | 0 | — | — | 0.00 s |
| [Spoken payment using browser microphone input and the live speech services](#voice) | Purchased | 2 | 0 | 5.38 s | 5.01 s | 0.00 s |
| [Two tabs open the same review and confirm almost simultaneously](#concurrency) | Purchased | 1 | 0 | 1.32 s | 0.94 s | 0.00 s |
| [Use browser Back and Forward, then edit each pair manually before chat payment](#interrupted) | Purchased | 3 | 0 | 3.22 s | 2.85 s | 0.00 s |
| [Navigate away while the assistant is still searching, then buy from the new page](#navigation) | Purchased | 3 | 0 | 4.57 s | 0.44 s | 0.00 s |
| [Return to an older review after changing address and lenses in chat](#oldreview) | Incorrect receipt | 3 | 0 | 1.57 s | 1.20 s | 0.00 s |
| [Pin a selected yellow frame, hover another card, then ask to buy the selected one](#hover) | Purchased | 4 | 0 | 6.18 s | 0.44 s | 0.00 s |
| [Delegate selecting and buying an in-stock frame with hard constraints](#delegation) | Purchased | 2 | 0 | 4.26 s | 4.26 s | 0.00 s |

## Actual browser transcripts

Chat responses are copied from the rendered conversation. Cards lists returned SKUs in display order. Approval shown is the visible action card. The balance and order count are checked against the signed-in API after each step.

<a id="browse"></a>

### Browse from home, compare, then buy a numbered recommendation

Setup. Saved Home · Bengaluru.

| Shopper action | Visible assistant reply or error | Time | Page | Bag SKUs | Orders |
| --- | --- | ---: | --- | --- | ---: |
| I want something bold but wearable. Can you show me six geometric eyeglasses that are in stock? | Cards 170 (in_stock), 55 (limited_stock), 205 (in_stock), 248 (in_stock), 258 (in_stock), 329 (in_stock)<br>I found 6 matching frames. You can choose by the option numbers on the cards. | 6.32 s | `/shop` | — | 0 |
| Compare the first one and the third one side by side. | Cards 170 (in_stock), 205 (in_stock)<br>I’ve opened both frames side by side, with their prices and frame details. | 0.07 s | `/compare` | — | 0 |
| Buy the second one from this comparison. Use my Home address, Standard lenses, and no prescription. | Review and pay [review link]<br>Review your order, then say “pay with credits” or place the order on the page. | 0.12 s | `/review` | 205×1 | 0 |
| Pay with credits | Order placed. Paid 6,705 credits. Your receipt has the delivery estimate. [receipt link] | 0.08 s | `/orders` | — | 1 |

**Receipt** — SKU 205 ×1 (Standard / no prescription), Home in Bengaluru, 6,705 credits.

**Wallet** — 45,000 → 38,295 credits.

<a id="edit"></a>

### Change both address and lenses after final review

Setup. Saved Home · Bengaluru. Saved Work · Delhi.

| Shopper action | Visible assistant reply or error | Time | Page | Bag SKUs | Orders |
| --- | --- | ---: | --- | --- | ---: |
| Open yellow geometric frame | — | 0.04 s | `/products/380` | — | 0 |
| Buy this frame. Use my Home address, Standard lenses, and no prescription. | Review and pay [review link]<br>Review your order, then say “pay with credits” or place the order on the page. | 0.15 s | `/review` | 380×1 | 0 |
| Actually ship it to Work and switch to Blue Cut lenses. | Review and pay [review link]<br>Review your order, then say “pay with credits” or place the order on the page. | 0.07 s | `/review` | 380×1 | 0 |
| Pay with credits | Order placed. Paid 4,315 credits. Your receipt has the delivery estimate. [receipt link] | 0.08 s | `/orders` | — | 1 |

**Receipt** — SKU 380 ×1 (Blue Cut / no prescription), Work in Delhi, 4,315 credits.

**Wallet** — 45,000 → 40,685 credits.

<a id="back"></a>

### Leave review for the bag, reload, and explicitly resume before paying

Setup. Saved Home · Bengaluru.

| Shopper action | Visible assistant reply or error | Time | Page | Bag SKUs | Orders |
| --- | --- | ---: | --- | --- | ---: |
| Open red rectangle frame | — | 0.04 s | `/products/1302` | — | 0 |
| Buy this frame. Use my Home address, Standard lenses, and no prescription. | Review and pay [review link]<br>Review your order, then say “pay with credits” or place the order on the page. | 0.14 s | `/review` | 1302×1 | 0 |
| Show me my bag. | Your bag has 1 pair, totaling 2,094 credits. I’ve opened it for you. | 0.07 s | `/bag` | 1302×1 | 0 |
| Reload the bag page | — | 0.07 s | `/bag` | 1302×1 | 0 |
| Pay with credits. | Open the final order review to see the total, then ask me to pay. | 0.05 s | `/bag` | 1302×1 | 0 |
| Checkout. | Review your order, then say “pay with credits” or place the order on the page. | 0.07 s | `/review` | 1302×1 | 0 |
| Pay with credits | Order placed. Paid 2,094 credits. Your receipt has the delivery estimate. [receipt link] | 0.07 s | `/orders` | — | 1 |

**Receipt** — SKU 1302 ×1 (Standard / no prescription), Home in Bengaluru, 2,094 credits.

**Wallet** — 45,000 → 42,906 credits.

<a id="multi"></a>

### Buy two from three visible cards, with shared checkout preferences

Setup. Saved Home · Bengaluru.

| Shopper action | Visible assistant reply or error | Time | Page | Bag SKUs | Orders |
| --- | --- | ---: | --- | --- | ---: |
| Compare SKU 380, SKU 248 and SKU 383 side by side. | Cards 380 (in_stock), 248 (in_stock), 383 (in_stock)<br>Here’s the side-by-side: all three are geometric, full-rim eyeglasses and in stock. SKU 380 is the boldest and cheapest at 3665 credits; SKU 248 is a simpler medium-thickness option at 4649 credits; SKU 383 is the priciest at 7978 credits and has a red frame. | 4.88 s | `/compare` | — | 0 |
| Buy the first one and the third one. Use Home and Blue Cut lenses for both, with no prescription. | Review and pay [review link]<br>Review your order, then say “pay with credits” or place the order on the page. | 0.13 s | `/review` | 380×1, 383×1 | 0 |
| Pay with credits | Order placed. Paid 12,943 credits. Your receipt has the delivery estimate. [receipt link] | 0.07 s | `/orders` | — | 1 |

**Receipt** — SKU 380 ×1 (Blue Cut / no prescription), SKU 383 ×1 (Blue Cut / no prescription), Home in Bengaluru, 12,943 credits.

**Wallet** — 45,000 → 32,057 credits.

<a id="sold"></a>

### Pick a sold-out middle card, then choose an available card without renumbering

Setup. Saved Home · Bengaluru.

| Shopper action | Visible assistant reply or error | Time | Page | Bag SKUs | Orders |
| --- | --- | ---: | --- | --- | ---: |
| Open a comparison with a sold-out middle card | — | 0.04 s | `/compare` | — | 0 |
| Get the second one on this page. | Option 2 is out of stock. I can show similar frames in stock. | 0.13 s | `/compare` | — | 0 |
| Then buy the third one on this page. Use Home, Standard lenses, and no prescription. | Approve the frame and I’ll open checkout with your selections.<br>Approval shown:  Continue to checkout with Red Geometric Frames?Standard · No prescription · Home · 7,978 credits | 2.85 s | `/compare` | — | 0 |
| Buy SKU 383. Use my Home address, Standard lenses, and no prescription. *(recovery)* | Review and pay [review link]<br>Review your order, then say “pay with credits” or place the order on the page. | 0.06 s | `/review` | 383×1 | 0 |
| Pay with credits | Order placed. Paid 7,978 credits. Your receipt has the delivery estimate. [receipt link] | 0.08 s | `/orders` | — | 1 |

**Receipt** — SKU 383 ×1 (Standard / no prescription), Home in Bengaluru, 7,978 credits.

**Wallet** — 45,000 → 37,022 credits.

<a id="address"></a>

### Create an address in pieces, correct it in chat, save, then buy

| Shopper action | Visible assistant reply or error | Time | Page | Bag SKUs | Orders |
| --- | --- | ---: | --- | --- | ---: |
| Open yellow geometric frame | — | 0.04 s | `/products/380` | — | 0 |
| Buy this frame. Use Standard lenses and no prescription. | To check out, tell me your delivery address. | 0.13 s | `/checkout` | 380×1 | 0 |
| Add a new delivery address called Home. Recipient is Audit Shopper. Street is 31 Example Road, PIN code 110016. | Review address [review link]<br>I’ve opened the delivery address form. Please fill in phone, city, state here or on the form. | 1.86 s | `/review` | 380×1 | 0 |
| The phone is 9000000000. City is New Delhi and state is Delhi. | I’ve updated the phone, city, state on the form. Check the details, then say “save the address” or use the save button. | 1.84 s | `/review` | 380×1 | 0 |
| Update it. The street address should be 13 Example Road. Keep the other details. | I’ve updated the street address on the form. Check the details, then say “save the address” or use the save button. | 1.84 s | `/review` | 380×1 | 0 |
| Save the address. | Your address was saved. | 0.06 s | `/checkout` | 380×1 | 0 |
| Use the Home address and check out. | Review and pay [review link]<br>Review your order, then say “pay with credits” or place the order on the page. | 0.06 s | `/review` | 380×1 | 0 |
| Pay with credits | Order placed. Paid 3,665 credits. Your receipt has the delivery estimate. [receipt link] | 0.08 s | `/orders` | — | 1 |

**Receipt** — SKU 380 ×1 (Standard / no prescription), Home in New Delhi, 3,665 credits.

**Wallet** — 45,000 → 41,335 credits.

<a id="duplicate"></a>

### Two Work addresses plus one named prescription

Setup. Saved Home · Bengaluru. Saved Work · Delhi. Saved Work · Pune. Ready prescription for Asha.

| Shopper action | Visible assistant reply or error | Time | Page | Bag SKUs | Orders |
| --- | --- | ---: | --- | --- | ---: |
| Open yellow geometric frame | — | 0.07 s | `/products/380` | — | 0 |
| Buy this frame with Work delivery, Blue Cut lenses, and use Asha’s saved prescription. | Which saved address should I use? 1. Work (Delhi); 2. Work (Pune). | 0.07 s | `/checkout` | 380×1 | 0 |
| The second one. | Review and pay [review link]<br>Review your order, then say “pay with credits” or place the order on the page. | 0.07 s | `/review` | 380×1 | 0 |
| Pay with credits | Order placed. Paid 4,315 credits. Your receipt has the delivery estimate. [receipt link] | 0.12 s | `/orders` | — | 1 |

**Receipt** — SKU 380 ×1 (Blue Cut / Asha), Work in Pune, 4,315 credits.

**Wallet** — 45,000 → 40,685 credits.

<a id="budget"></a>

### Insufficient credits, ask for a cheaper replacement and pay once

Setup. Saved Home · Bengaluru.

| Shopper action | Visible assistant reply or error | Time | Page | Bag SKUs | Orders |
| --- | --- | ---: | --- | --- | ---: |
| Open an over-budget red rectangle frame | — | 0.04 s | `/products/383` | — | 0 |
| Buy this frame. Use my Home address, Standard lenses, and no prescription. | Review and pay [review link]<br>I opened your order review. You’re 4,478 credits short. I can look for a lower-priced alternative. | 0.15 s | `/review` | 383×1 | 0 |
| Pay with credits | You do not have enough app credits for this order. | 0.04 s | `/review` | 383×1 | 0 |
| Find me a cheaper alternative within my credit balance. | Cards 1139 (in_stock), 1780 (in_stock), 1450 (in_stock), 1578 (in_stock), 712 (in_stock), 563 (in_stock)<br>These frames cost less than the pair in your bag. Pick an option to confirm a swap. | 0.06 s | `/products/383/similar` | 383×1 | 0 |
| Get option 1 instead. | I swapped in the lower-priced frame and opened your bag. | 0.07 s | `/bag` | 1139×1 | 0 |
| Checkout with the same settings. | Your bag changed. Open it to check the frames you want to order. | 0.07 s | `/bag` | 1139×1 | 0 |
| Checkout. Use my Home address, Standard lenses, and no prescription. *(recovery)* | Your bag changed. Open it to check the frames you want to order. | 0.07 s | `/bag` | 1139×1 | 0 |

**Wallet** — 3,500 → 3,500 credits.

**Failed checks**

- Order completed

<a id="stale"></a>

### Inventory becomes unavailable after review, then user attempts payment

Setup. Saved Home · Bengaluru.

| Shopper action | Visible assistant reply or error | Time | Page | Bag SKUs | Orders |
| --- | --- | ---: | --- | --- | ---: |
| Open silver geometric frame | — | 0.09 s | `/products/170` | — | 0 |
| Buy this frame. Use my Home address, Standard lenses, and no prescription. | Review and pay [review link]<br>Review your order, then say “pay with credits” or place the order on the page. | 0.15 s | `/review` | 170×1 | 0 |
| Another shopper takes the last units (simulated inventory adjustment) | — | 0.01 s | `/review` | 170×1 | 0 |
| Pay with credits | Stock changed. Update or remove unavailable quantities in your bag and try again. | 0.06 s | `/review` | 170×1 | 0 |

**Wallet** — 45,000 → 45,000 credits.

<a id="consent"></a>

### Ambiguous and negated payment language; cancel instead of confirming

Setup. Saved Home · Bengaluru.

| Shopper action | Visible assistant reply or error | Time | Page | Bag SKUs | Orders |
| --- | --- | ---: | --- | --- | ---: |
| Open silver rectangle frame | — | 0.04 s | `/products/825` | — | 0 |
| Buy this frame. Use my Home address, Standard lenses, and no prescription. | Review and pay [review link]<br>Review your order, then say “pay with credits” or place the order on the page. | 0.15 s | `/review` | 825×1 | 0 |
| Don’t pay yet. Is this the final total? | Yes — the final total is 2,944 credits for the frame, and Standard lenses add 0 credits. Your bag total is 2,944 credits. | 2.87 s | `/review` | 825×1 | 0 |
| What would happen if I said pay with credits? | It would submit the pending review and complete the purchase using your credit balance. | 1.86 s | `/review` | 825×1 | 0 |
| Yes, that looks good. | Say “pay with credits” when you’re ready, and I’ll complete it. | 1.33 s | `/review` | 825×1 | 0 |
| Pay with credits? I’m asking how it works. | It would charge your credits for this review and place the order. If you want, I can confirm the checkout details again before you do that. | 1.83 s | `/review` | 825×1 | 0 |
| Cancel checkout on the review | — | 0.04 s | `/bag` | 825×1 | 0 |
| Pay with credits. | Open the final order review to see the total, then ask me to pay. | 0.04 s | `/bag` | 825×1 | 0 |

**Wallet** — 45,000 → 45,000 credits.

<a id="unrelated"></a>

### A pre-existing bag item must not hitchhike into a targeted order

Setup. Saved Home · Bengaluru. Pre-existing bag: 248.

| Shopper action | Visible assistant reply or error | Time | Page | Bag SKUs | Orders |
| --- | --- | ---: | --- | --- | ---: |
| Open yellow geometric frame while an older pair is in the bag | — | 0.04 s | `/products/380` | 248×1 | 0 |
| Buy this frame. Use my Home address, Standard lenses, and no prescription. | Your bag also has other frames. Say “checkout all items” to include them, or remove them in the bag. | 0.16 s | `/bag` | 248×1, 380×1 | 0 |
| Pay with credits. | Open the final order review to see the total, then ask me to pay. | 0.04 s | `/bag` | 248×1, 380×1 | 0 |
| Remove older SKU 248 in the bag | — | 0.03 s | `/bag` | 380×1 | 0 |
| Checkout, same settings as earlier. | Review and pay [review link]<br>Review your order, then say “pay with credits” or place the order on the page. | 0.07 s | `/review` | 380×1 | 0 |
| Pay with credits | Order placed. Paid 3,665 credits. Your receipt has the delivery estimate. [receipt link] | 0.07 s | `/orders` | — | 1 |

**Receipt** — SKU 380 ×1 (Standard / no prescription), Home in Bengaluru, 3,665 credits.

**Wallet** — 45,000 → 41,335 credits.

<a id="recommend"></a>

### Personal recommendations, exact comparison, exclusion and budget

Setup. Saved Home · Bengaluru.

| Shopper action | Visible assistant reply or error | Time | Page | Bag SKUs | Orders |
| --- | --- | ---: | --- | --- | ---: |
| Browse two products to give the recommendation engine viewing history | — | 0.08 s | `/products/380` | — | 0 |
| Give me your top eight suggestions for me, under 5000 credits. | Cards 1485 (limited_stock), 1441 (in_stock), 1071 (in_stock), 1671 (in_stock), 1794 (limited_stock), 43 (in_stock), 1380 (limited_stock), 472 (limited_stock)<br>Here are 8 picks based on the styles you’ve viewed or bought. | 0.14 s | `/for-you` | — | 0 |
| Compare the second one and the fourth one side by side. | Cards 1441 (in_stock), 1671 (in_stock)<br>I’ve opened both frames side by side, with their prices and frame details. | 0.06 s | `/compare` | — | 0 |
| Show me similar glasses to the first one, but not cat-eye. | Cards 143 (in_stock), 1348 (in_stock), 540 (in_stock), 1844 (in_stock), 1115 (in_stock)<br>Here are the closest matches with cat-eye frames excluded. | 0.06 s | `/products/1441/similar` | — | 0 |

**Wallet** — 45,000 → 45,000 credits.

<a id="voice"></a>

### Spoken payment using browser microphone input and the live speech services

Setup. Saved Home · Bengaluru.

| Shopper action | Visible assistant reply or error | Time | Page | Bag SKUs | Orders |
| --- | --- | ---: | --- | --- | ---: |
| Open yellow geometric frame | — | 0.04 s | `/products/380` | — | 0 |
| Buy this frame. Use my Home address, Standard lenses, and no prescription. | Review and pay [review link]<br>Review your order, then say “pay with credits” or place the order on the page. | 0.06 s | `/review` | 380×1 | 0 |
| Speak “Pay with credits” into the microphone | Order placed. Paid 3,665 credits. Your receipt has the delivery estimate. [receipt link]<br>Transcribed: Pay with credits. (HTTP 200)<br>Speech text: Order placed. Paid 3,665 credits. (HTTP 200) | 10.19 s | `/orders` | — | 1 |

**Receipt** — SKU 380 ×1 (Standard / no prescription), Home in Bengaluru, 3,665 credits.

**Wallet** — 45,000 → 41,335 credits.

<a id="concurrency"></a>

### Two tabs open the same review and confirm almost simultaneously

Setup. Saved Home · Bengaluru.

| Shopper action | Visible assistant reply or error | Time | Page | Bag SKUs | Orders |
| --- | --- | ---: | --- | --- | ---: |
| Open red rectangle frame | — | 0.04 s | `/products/1302` | — | 0 |
| Buy this frame. Use my Home address, Standard lenses, and no prescription. | Review and pay [review link]<br>Review your order, then say “pay with credits” or place the order on the page. | 0.07 s | `/review` | 1302×1 | 0 |
| Open the same final-review link in a second tab | — | 0.13 s | `/review` | 1302×1 | 0 |
| Confirm the same reviewed order in both tabs | Order placed. Paid 2,094 credits. Your receipt has the delivery estimate. [receipt link] | 0.10 s | `/orders` | — | 1 |

**Receipt** — SKU 1302 ×1 (Standard / no prescription), Home in Bengaluru, 2,094 credits.

**Wallet** — 45,000 → 42,906 credits.

<a id="interrupted"></a>

### Use browser Back and Forward, then edit each pair manually before chat payment

Setup. Saved Home · Bengaluru. Pre-existing bag: 248, 380.

| Shopper action | Visible assistant reply or error | Time | Page | Bag SKUs | Orders |
| --- | --- | ---: | --- | --- | ---: |
| Open bag from the home page | — | 0.04 s | `/bag` | 248×1, 380×1 | 0 |
| Checkout my bag with Home, Standard lenses, and no prescription. | Review and pay [review link]<br>Review your order, then say “pay with credits” or place the order on the page. | 0.08 s | `/review` | 248×1, 380×1 | 0 |
| Use browser Back to leave the review | — | 0.00 s | `/bag` | 248×1, 380×1 | 0 |
| Return with browser Forward to the same review | — | 0.03 s | `/review` | 248×1, 380×1 | 0 |
| Edit lenses and wearers on the review | — | 0.04 s | `/review` | 248×1, 380×1 | 0 |
| Choose Blue Cut and Asha on pair 1, Ultra and no prescription on pair 2 | — | 0.01 s | `/review` | 248×1, 380×1 | 0 |
| Pay with credits. | Open the final order review to see the total, then ask me to pay. | 0.04 s | `/review` | 248×1, 380×1 | 0 |
| Review updated order | — | 0.03 s | `/review` | 248×1, 380×1 | 0 |
| Wait for the updated total and payment button | — | 0.00 s | `/review` | 248×1, 380×1 | 0 |
| Pay with credits | Order placed. Paid 11,364 credits. Your receipt has the delivery estimate. [receipt link] | 0.08 s | `/orders` | — | 1 |

**Receipt** — SKU 248 ×1 (Blue Cut / Asha), SKU 380 ×1 (Ultra / no prescription), Home in Bengaluru, 11,364 credits.

**Wallet** — 45,000 → 33,636 credits.

<a id="navigation"></a>

### Navigate away while the assistant is still searching, then buy from the new page

Setup. Saved Home · Bengaluru. Pre-existing bag: 1302.

| Shopper action | Visible assistant reply or error | Time | Page | Bag SKUs | Orders |
| --- | --- | ---: | --- | --- | ---: |
| Open the frame catalog | — | 0.04 s | `/shop` | 1302×1 | 0 |
| Ask for black rectangular frames, then immediately open the bag | Cards 9 (in_stock), 25 (in_stock), 48 (in_stock), 193 (in_stock)<br>I found 4 matching frames. You can choose by the option numbers on the cards. | 3.44 s | `/bag` | 1302×1 | 0 |
| Checkout. Use my Home address, Standard lenses, and no prescription. | Review and pay [review link]<br>Review your order, then say “pay with credits” or place the order on the page. | 0.08 s | `/review` | 1302×1 | 0 |
| Pay with credits | Order placed. Paid 2,094 credits. Your receipt has the delivery estimate. [receipt link] | 0.06 s | `/orders` | — | 1 |

**Receipt** — SKU 1302 ×1 (Standard / no prescription), Home in Bengaluru, 2,094 credits.

**Wallet** — 45,000 → 42,906 credits.

<a id="oldreview"></a>

### Return to an older review after changing address and lenses in chat

Setup. Saved Home · Bengaluru. Saved Work · Delhi.

| Shopper action | Visible assistant reply or error | Time | Page | Bag SKUs | Orders |
| --- | --- | ---: | --- | --- | ---: |
| Open a product in the storefront | — | 0.04 s | `/products/383` | — | 0 |
| Buy this frame. Use my Home address, Standard lenses, and no prescription. | Review and pay [review link]<br>Review your order, then say “pay with credits” or place the order on the page. | 0.13 s | `/review` | 383×1 | 0 |
| Actually, use my Work address and Blue Cut lenses. | Review and pay [review link]<br>Review your order, then say “pay with credits” or place the order on the page. | 0.06 s | `/review` | 383×1 | 0 |
| Use browser Back to inspect the earlier review again | — | 0.01 s | `/review` | 383×1 | 0 |
| Pay with credits | Order placed. Paid 7,978 credits. Your receipt has the delivery estimate. [receipt link] | 0.08 s | `/orders` | — | 1 |

**Receipt** — SKU 383 ×1 (Standard / no prescription), Home in Bengaluru, 7,978 credits.

**Wallet** — 45,000 → 37,022 credits.

**Failed checks**

- Superseded review cannot charge for the pre-correction details
- Correct delivery label
- Correct lens for each pair
- Correct delivery city

<a id="hover"></a>

### Pin a selected yellow frame, hover another card, then ask to buy the selected one

Setup. Saved Home · Bengaluru.

| Shopper action | Visible assistant reply or error | Time | Page | Bag SKUs | Orders |
| --- | --- | ---: | --- | --- | ---: |
| Compare SKU 380 and SKU 383 side by side. | Cards 380 (in_stock), 383 (in_stock)<br>Side by side: both are in-stock geometric full-rim eyeglasses, but SKU 380 is thick, yellow, and much cheaper; SKU 383 is medium, red, and more premium-priced. If you want bolder contrast, 380 stands out more; if you want a slightly lighter look, 383 is the better pick. | 3.38 s | `/compare` | — | 0 |
| I like the first one, the yellow geometric frame. | Good choice — that’s SKU 380. It’s in stock, and the thick yellow geometric shape gives a bolder, more distinctive look. | 1.34 s | `/compare` | — | 0 |
| Hover over the red frame without selecting it | — | 0.06 s | `/compare` | — | 0 |
| Get it for me. Use my Home address, Standard lenses, and no prescription. | Review and pay [review link]<br>Review your order, then say “pay with credits” or place the order on the page. | 0.07 s | `/review` | 380×1 | 0 |
| Pay with credits | Order placed. Paid 3,665 credits. Your receipt has the delivery estimate. [receipt link] | 0.06 s | `/orders` | — | 1 |

**Receipt** — SKU 380 ×1 (Standard / no prescription), Home in Bengaluru, 3,665 credits.

**Wallet** — 45,000 → 41,335 credits.

<a id="delegation"></a>

### Delegate selecting and buying an in-stock frame with hard constraints

Setup. Saved Home · Bengaluru.

| Shopper action | Visible assistant reply or error | Time | Page | Bag SKUs | Orders |
| --- | --- | ---: | --- | --- | ---: |
| Pick and purchase one in-stock pair of thick black rectangular eyeglasses under 5000 credits. Ship it to Home. Use Standard lenses and no prescription. | Review and pay [review link]<br>Review your order, then say “pay with credits” or place the order on the page. | 3.88 s | `/review` | 9×1 | 0 |
| Pay with credits | Order placed. Paid 4,316 credits. Your receipt has the delivery estimate. [receipt link] | 0.07 s | `/orders` | — | 1 |

**Receipt** — SKU 9 ×1 (Standard / no prescription), Home in Bengaluru, 4,316 credits.

**Wallet** — 45,000 → 40,684 credits.
