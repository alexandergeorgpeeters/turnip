"""Write an Easy Comext batch-query XML for validating modal choice against EU import statistics.

Easy Comext (dataset DS-059334, "Extra-EU trade since 2002 by mode of transport") can import a query as XML
(Query -> existing queries -> import). This script derives the query from an XML you exported from Easy Comext
(the template, which fixes the schema and dataset ids) and swaps in the dimension elements below:

  REPORTER        the 27 member states (no `EU` aggregate, so nothing is counted twice)
  PARTNER         every partner code in the label file of an earlier extract (`comext.zip`), minus the `EXT_EU` aggregate
  PRODUCT         PRODUCTS below plus TOTAL; disjoint (no HS2 chapter alongside its own HS4 headings)
  FLOW            1 = import
  TRANSPORT_MODE  1 sea, 2 rail, 3 road, 4 air, 8 inland waterway (mode at the EU border)
  PERIOD          annual, `YYYY52` = January-December
  INDICATORS      QUANTITY_KG, VALUE_EUR

Usage: python scripts/make_comext_query.py [--template data/external/DEFAULT_DS-059334__*.xml]
                                          [--partner-source data/external/comext.zip]
                                          [--out data/external/comext_query_food_by_member_state.xml]
Import the result in Easy Comext, run it (batch), and put the downloaded zip under data/external.
"""

import argparse
import copy
import csv
import glob
import io
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

MEMBER_STATES = "AT BE BG CY CZ DE DK EE ES FI FR GR HR HU IE IT LT LU LV MT NL PL PT RO SE SI SK".split()
YEARS = range(2021, 2026)
MODES = ["1", "2", "3", "4", "8"]
INDICATORS = ["QUANTITY_KG", "VALUE_EUR"]

# Class -> HS codes. Chapters (2 digits) where the chapter is homogeneous, headings (4 digits) where it is not.
PRODUCTS = {
    "slow_ambient": ["10", "12", "15", "17", "23"],  # cereals (incl. rice), oilseeds, fats and oils, sugar, feed residues
    "medium_ambient": ["09", "11", "18", "19", "20", "21", "22"],  # coffee/tea/spices, milling, cocoa, preparations, beverages
    "refrigerated": [f"{h:04d}" for h in [*range(201, 211), *range(301, 309), *range(401, 411)]],  # meat, fish, dairy
    "fresh": [f"{h:04d}" for h in [*range(601, 605), *range(701, 715), *range(801, 815)]],  # flowers, vegetables, fruit and nuts
}
ALL_PRODUCTS = ["TOTAL"] + [code for codes in PRODUCTS.values() for code in codes]


def partner_codes(source):
    """Partner codes from the PARTNER block of the label file inside an earlier Comext extract."""
    with zipfile.ZipFile(source) as z:
        name = next(n for n in z.namelist() if n.startswith("label-"))
        blocks = z.read(name).decode("utf-8").replace("\r\n", "\n").split("\n\n")
    block = next(b for b in blocks if b.startswith("PARTNER"))
    rows = csv.reader(io.StringIO("\n".join(block.split("\n")[1:])))
    return [r[0] for r in rows if r and r[0] and r[0] != "EXT_EU"]


def set_elements(dim, codes):
    """Replace the <ele> children of a dimension, copying the attributes of its first element."""
    list_ele = dim.find("list-ele")
    proto = copy.deepcopy(list_ele.find("ele"))
    for ele in list(list_ele):
        list_ele.remove(ele)
    for code in codes:
        ele = copy.deepcopy(proto)
        ele.set("code", code)
        list_ele.append(ele)


def build_query(template, partners):
    tree = ET.parse(template)
    root = tree.getroot()
    plan = root.find("plan-def")
    plan.find("name").text = "FOOD_BY_MEMBER_STATE"
    dims = plan.find("list-dim")
    by_name = {d.find("name").text: d for d in dims.findall("dim")}

    set_elements(by_name["REPORTER"], MEMBER_STATES)
    set_elements(by_name["PARTNER"], partners)
    set_elements(by_name["PRODUCT"], ALL_PRODUCTS)
    set_elements(by_name["FLOW"], ["1"])
    set_elements(by_name["TRANSPORT_MODE"], MODES)
    set_elements(by_name["PERIOD"], [f"{y}52" for y in YEARS])
    set_elements(by_name["INDICATORS"], INDICATORS)

    # One indicator <dim> per indicator: clone the template's VALUE_EUR one, drop the rest.
    proto = by_name["VALUE_EUR"]
    for name in ("VALUE_EUR", "VALUE_NAC"):
        dims.remove(by_name[name])
    for i, name in enumerate(INDICATORS):
        dim = copy.deepcopy(proto)
        dim.find("index").text = str(7 + i)
        for tag in ("name", "dim-dispname", "dim-dispnameind"):
            dim.find(tag).text = name
        dims.append(dim)
    dims.find("num-dim").text = str(len(dims.findall("dim")))
    return tree


def main(template, partner_source, out):
    partners = partner_codes(partner_source)
    tree = build_query(template, partners)
    ET.indent(tree, space=" ")
    tree.write(out, encoding="UTF-8", xml_declaration=True)
    print(
        f"wrote {out}: {len(MEMBER_STATES)} reporters x {len(partners)} partners x {len(ALL_PRODUCTS)} products "
        f"x {len(MODES)} modes x {len(YEARS)} years x {len(INDICATORS)} indicators",
        flush=True,
    )


if __name__ == "__main__":
    default_template = sorted(glob.glob(str(REPO / "data/external/DEFAULT_DS-059334_*.xml")))
    parser = argparse.ArgumentParser(description="Write an Easy Comext batch-query XML from an exported template")
    parser.add_argument("--template", default=default_template[-1] if default_template else None)
    parser.add_argument("--partner-source", default=str(REPO / "data/external/comext.zip"))
    parser.add_argument("--out", default=str(REPO / "data/external/comext_query_food_by_member_state.xml"))
    args = parser.parse_args()
    if not args.template:
        sys.exit("no exported template found under data/external; export a query from Easy Comext first")
    main(args.template, args.partner_source, args.out)
