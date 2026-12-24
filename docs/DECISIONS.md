# Decisions and trade-offs

Why the project is built the way it is, what each choice cost, and what would change our mind.

## Vanilla JavaScript, no framework and no build step for scripts

**Why.** The users are farmers on cheap phones and slow networks, so what matters is how much has to arrive before something useful shows. The browser loads
the same files that are in the repository: no bundler to configure, nothing between a bug and its line number, and the whole app also runs as static files on
GitHub Pages.

**Cost.** We do by hand what a framework gives: templates are strings, so every value must go through `esc()`, and a test renders every page with hostile input
because one forgotten call is a security hole. There are no components, so pages repeat some markup. Without a bundler, many small files each cost a round trip:
on slow 3G that was the biggest problem we measured, and it needed on-demand pages and generated preloads to fix ([PERFORMANCE.md](PERFORMANCE.md)).

**Would change it.** Several people working on the interface at once, or screens with a lot of shared live state.

## Our own thin SQL layer instead of an ORM's queries

**Why.** The hard part of a marketplace is two people acting at the same moment: two buyers, one lot. That is solved with row locks, unique indexes and one
transaction, and we want to read those in the code rather than guess what an ORM sends. Tables are still declared once with SQLAlchemy, and Alembic makes the
migrations, so only the queries are ours. It also let the move from SQLite to PostgreSQL happen without rewriting every route.

**Cost.** `server/db.py` is code we maintain. Queries are strings, so a misspelt column is found by a test rather than an editor. Every value has to be bound with
`?`; the security scan flags each query built with an f-string and someone has to read it.

**Would change it.** Many more tables with simple create-and-list screens, where hand-written SQL is only typing.

## A forecast that says when it is wrong or old

**Why.** The model is LightGBM, tested on 382,932 forecasts it had not seen. Overall it has an error of 10.33% against 10.06% for a plain 7-day average, so it does
**not** beat the best simple method; it does for soybean and wheat. We publish that table instead of comparing only with last week's price, which the model beats easily.
A farmer may hold a crop because of this number, and a wrong promise costs them money. For the same reason the app picks a method per market on validation data, shows a
range, and stops using a forecast whose data is old: the committed data ends in April 2026, so today the app says "out of date" and falls back to simple rules.

**Cost.** The headline is less impressive, and until someone adds a data.gov.in key the forecasting work is mostly invisible.

**Would change it.** Fresh daily data, plus arrivals and weather as inputs. Then measure again and publish whatever comes out.

## The phone acts first, the server decides

**Why.** Networks drop in a field. An action shows at once and is sent in order, and then the server's state replaces the phone's. Money, stock and permissions are
decided only on the server.

**Cost.** Three modes to get right (static demo, demo server, real), and a user can briefly see something the server then refuses.

## PostgreSQL is the truth, Redis only carries messages

**Why.** If Redis loses everything, no deal is lost: events are sent after the database commit, and messages that must arrive wait in a database table until they
have. Every background job can run twice safely.

**Cost.** Two services to run instead of one, and no in-memory mode for a quick start.

## Encrypting PAN, GSTIN and authenticator keys in the application

**Why.** The likely leak is a copied backup or a dump. With the key outside the database, those values are unreadable in a copy.

**Cost.** Lose the key and the values are gone. It does not protect against someone who controls the running server, and the scanned documents themselves are not
encrypted by the app ([SECURITY.md](SECURITY.md)).
