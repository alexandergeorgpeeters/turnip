# Worked examples: the method on real journeys

> **What this is:** figures that follow one product through three countries, and one journey routed under all six product classes, with what to take from them.
> **Read this when:** you want to see the model's behaviour before reading the mechanics, or you changed cost parameters and want to regenerate the pictures. Figures are committed in [../figures/](../figures/).

**The method end to end, for one product at a time.** Each figure follows a product
through three countries: a raster point per stop (the insets), joined by the route
the pipeline decides for each leg. The cultivation point uses the crop-specific
CROPGRIDS layer (a per-crop preview; the committed `--legs roles` run uses all
crops, shown as the grey dot in inset 1). Regenerate one with
`python scripts/plot_product_journey_figure.py --journey coffee|chocolate|orange_juice|cotton`
(or `--journey all`).

![Journey of a coffee: grown in Brazil, processed in Italy, consumed in Canada](../figures/coffee_journey_br_it_ca.png)

Each crop is now routed under its own **generalized-cost product class**
(`config.CROP_PRODUCT_CLASSES` - see [generalized-cost.md](generalized-cost.md) section 5.2), not a single
shared default, and the figures show it:

| Journey | Class | Total distance | Total cost | Modes |
|---|---|---|---|---|
| Coffee (Brazil→Italy→Canada) | `normal_ambient` | 18,019 km | ≈2,423 EUR/t | road, sea |
| [Chocolate](../figures/chocolate_journey_ci_be_cn.png) (Ivory Coast→Belgium→China) | `bulk_ambient` | 25,932 km | ≈867 EUR/t | road, rail, sea, waterway |
| [Orange juice](../figures/orange_juice_journey_br_nl_ae.png) (Brazil→Netherlands→UAE) | `fresh_refrigerated` | 16,002 km | ≈13,545 EUR/t | road, air |
| [Cotton](../figures/cotton_journey_us_vn_es.png) (USA→Vietnam→Spain) | `bulk_ambient` | 29,819 km | ≈1,100 EUR/t | road, sea |

The pattern is exactly what the generalized-cost model is meant to produce:
`bulk_ambient` cargo (chocolate, cotton) has near-zero time-value, so distance
barely matters to cost - cotton's 29,819 km round trip (San Diego, via a
1,843 km road leg from West Texas, to Ho Chi Minh City to Valencia) costs
less per tonne than coffee's much shorter 18,019 km. `fresh_refrigerated`
orange juice is the opposite: the shortest journey of the four (16,002 km)
but by far the most expensive, because the raw oranges leg flies **direct**
from Brazil to the Netherlands (10,209 of 10,537 km by air) and again to the
UAE - a perishable crop's time-value swamps its money cost entirely.

### The six product classes on one journey

To see what the classes do to the *same* route, `scripts/plot_product_class_comparison_figure.py`
routes one leg (origin's cultivation point to destination's consumption point) under each of
the six classes, in a 2 x 3 grid (columns: bulk / normal / fresh, rows: ambient / refrigerated).
Only the cost weights change between panels. Three pairs, chosen from the six-class output
because their routes differ visibly:

| Pair | Bulk | Normal | Fresh |
|---|---|---|---|
| [France→India](../figures/product_classes_fr_in.png) | sea via Suez, ≈403 EUR/t | sea, ≈1,485 (ambient) / ≈1,537 (refrigerated) | air, ≈8,977 |
| [UAE→Vietnam](../figures/product_classes_ae_vn.png) | sea via Malacca, ≈339 | sea to Myanmar + 1,442 km road, ≈1,293 / ≈1,354 | air, ≈5,717 |
| [Nigeria→Saudi Arabia](../figures/product_classes_ng_sa.png) | sea around West Africa and through Suez, ≈559 | road only (7,200 km), ≈1,278 / ≈1,494 | air, ≈5,152 |

With the road rest-time rule (12 h at full speed per road run, then half speed) `normal`
no longer drives across Eurasia for France→India or UAE→Vietnam, and with the air
per-flight cost the short air hop over the Red Sea that briefly appeared on Nigeria→Saudi
is gone. What remains there is a single 7,200 km truck run, because sea is still dearer
(see [../decisions/0012-road-rest-time.md](../decisions/0012-road-rest-time.md) and [../decisions/0013-air-per-flight-cost.md](../decisions/0013-air-per-flight-cost.md)).

![Nigeria to Saudi Arabia routed under the six product classes](../figures/product_classes_ng_sa.png)

Regenerate with `python scripts/plot_product_class_comparison_figure.py --pair france_india|uae_vietnam|nigeria_saudi_arabia`
(or `--pair all`); it needs the cached graph but no rasters.
