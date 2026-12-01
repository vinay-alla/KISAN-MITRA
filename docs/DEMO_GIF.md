# Recording `docs/demo.gif` (60–90 seconds)

**Set-up.** Run `python devserver.py`. Open two windows side by side, each about 420 px wide: a normal window
(farmer) and a private window (buyer), both at http://127.0.0.1:8800. Use any screen recorder that saves GIF
(for example ScreenToGif on Windows). Aim for under 10 MB: 12 frames per second, about 900 px wide.

| # | Time | Window | Do | What the viewer should notice |
|---|---|---|---|---|
| 1 | 0–6 s | Farmer | Login screen → press **Try Demo Farmer Account** | three roles, one click in |
| 2 | 6–14 s | Farmer | Home screen; scroll to the recommendation | net return and reasons |
| 3 | 14–24 s | Farmer | **My Lots → Create New Lot**: Cotton, 18, Grade A → create | a new listing; the green **Live** badge |
| 4 | 24–32 s | Buyer | **Create Account** as a buyer (company "Demo Textiles") | separate second user |
| 5 | 32–44 s | Buyer | **Browse Lots** → bid ₹6,600 for 12 quintals on the cotton lot | the farmer's real lot is there |
| 6 | 44–52 s | Farmer | Do nothing — the **"New bid"** toast appears. Open the lot | real-time delivery |
| 7 | 52–62 s | Farmer | **Accept This Bid → Confirm** → Orders | order for 12 quintals, ₹79,200 |
| 8 | 62–68 s | Buyer | The "accepted" toast; **My Offers** shows *Accepted* | both sides stay in step |
| 9 | 68–78 s | Farmer | **Profile → हिंदी**, open Market | trilingual |
| 10 | 78–90 s | Farmer | **More → AI Assistant**: "Where should I sell 25 quintals of tomato?" | only if `ANTHROPIC_API_KEY` is set: tool chips appear. Otherwise stop at step 9 |

Save as `docs/demo.gif`, uncomment the image block at the top of `README.md`, and commit both.
