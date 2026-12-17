# Errata to the Lot Quality and Settlement Standard

The items below amend the standard for every extract. Later items take precedence over earlier
ones where they overlap.

## Item 1: section 9, Lot value

Section 9 is replaced by the following text.

The price of a lot is the price of its role: for a lot allocated to a contract, the contract price;
for a lot sold at spot or pledged, the row of `spot_prices.csv` for the lot's ready cycle, species
and grade. A price is given in minor units of a price class: a price of p in a class whose minor
exponent is e (`price_classes.csv`) is p times ten to the power of minus e US dollars per kilogram.

Prices are no longer rounded per kilogram, and the base and premium amounts are no longer rounded
on their own. The lot amount is the net weight in grams multiplied by the price, plus, for a
cooperative with a certification agreement, the net weight in grams multiplied by the certification
premium (`settlement_terms.json`), both converted to cents and added exactly; the sum is rounded
once to the nearest whole cent with exact halves going up. The lot value is the lot amount minus the
moisture deduction (section 10), minus the haulage share (section 11).

The net weight in grams is the gross weight in grams minus the bags multiplied by the tare of the
lot's bag type (`bag_types.csv`).

## Item 2: section 9 for public contracts

For lots allocated to a contract whose segment is `public`, section 9 applies as originally written
in the standard, with the price rounded per kilogram and the base and premium amounts each rounded
on their own, in place of item 1.
