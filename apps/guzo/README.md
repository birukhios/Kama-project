# Guzo (ጉዞ): travel, makers and guides in Ethiopia

Guzo is a travel companion for visitors to Ethiopia. Visitors explore heritage sites, record walks and treks, watch makers' stories at the site and share them, buy crafts shipped home, and book local guides.

`index.html` is a complete, clickable prototype in one file. Open it in a browser; on a phone it fills the screen.

## What the prototype does

| Area | Screens and interactions |
|---|---|
| Start | Splash, 3-step onboarding, welcome |
| Accounts | Sign up (name, email, password strength meter, country, role: traveller / maker / guide, terms), 6-digit email code with auto-advance, paste and resend timer, interests step, sign in, forgot password, demo account, sign out, edit profile |
| Explore | Home with trip card, badges and stats; search across sites, makers, crafts and guides; site pages with hours, best time and makers |
| Creator stories | Full-screen story with auto-advancing clips, tap to skip, follow, buy the product, share to feed with a caption, copy link |
| Feed | Shared stories and activities, Bravo with burst animation, Shop this |
| Record | Live timer, distance, altitude and stops, route drawing, pause, resume, finish, save and share, badges |
| Shop | Categories, product pages with maker and quantity, cart with quantities, checkout with address checks, shipping by country, payment method choice, order confirmation and tracking |
| Guides | Agencies, packages, booking sheet with date, travellers and notes |
| Profile | Stats, Ethiopia passport badges, orders, bookings, activities, settings (notifications, offline maps, units, language) |
| Makers | "Become a maker" form with story, video or photo preview and payout phone |

All data is sample data. Accounts, orders and bookings are saved in the browser's localStorage only. No payment is taken and no card details are asked for.

## Before a real launch

1. **App shell:** rebuild the screens in React Native (Expo) or Flutter so it ships to the App Store and Google Play, keeping this file as the design and behaviour reference.
2. **Accounts:** a real identity service (for example Supabase Auth, Firebase Auth or Keycloak) with email codes, password hashing, rate limits and account deletion.
3. **Payments:** a licensed provider. For cards from abroad: Stripe, Flutterwave or Chapa. For local payments: telebirr and M-Pesa APIs. Never handle card numbers in the app.
4. **Payouts to makers:** in birr through telebirr or bank transfer, with ID checks of each maker (Fayda).
5. **Shipping:** consolidated export with ETTE, Ethiopost and Ethiopian Cargo; real rates, customs forms and tracking numbers.
6. **Maps:** offline OpenStreetMap tiles (MapLibre) and real walking routes; GPS recording with background location permission.
7. **Stories:** video upload, compression and moderation before publishing.
8. **Guides:** licence checks with the tourism authorities; reviews only from completed bookings.
9. **Privacy and law:** consent screens, Personal Data Protection Proclamation No. 1321/2024, terms and privacy policy written by a lawyer.
10. **Content:** real makers, products, prices and agency data, collected with their consent.
