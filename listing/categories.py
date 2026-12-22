import json

import db


def _load_json(value):
    return json.loads(value) if isinstance(value, (str, bytes)) else value


def category_tree():
    """Drzewo kategorii; każda ma `filters` razem z odziedziczonymi po kategoriach nadrzędnych.

    `selectable` = kategoria bez podkategorii — tylko w takiej można dodać ogłoszenie.
    """
    with db.cursor(dictionary=True) as cursor:
        cursor.execute("SELECT id, name, parent_id FROM categories ORDER BY id")
        categories = cursor.fetchall()
        cursor.execute(
            "SELECT cf.category_id, f.id, f.name, f.definition FROM category_filters cf "
            "JOIN filters f ON f.id = cf.filter_id ORDER BY f.id"
        )
        assigned = cursor.fetchall()

    own_filters: dict[int, list[dict]] = {}
    for row in assigned:
        own_filters.setdefault(row["category_id"], []).append(
            {"id": row["id"], "name": row["name"], "definition": _load_json(row["definition"])}
        )

    nodes = {c["id"]: {"id": c["id"], "name": c["name"], "children": []} for c in categories}
    roots = []
    for c in categories:
        if c["parent_id"] is None:
            roots.append(nodes[c["id"]])
        else:
            nodes[c["parent_id"]]["children"].append(nodes[c["id"]])

    def fill(node, inherited: list[dict]):
        seen = {f["id"] for f in inherited}
        node["filters"] = inherited + [f for f in own_filters.get(node["id"], []) if f["id"] not in seen]
        node["selectable"] = not node["children"]
        for child in node["children"]:
            fill(child, node["filters"])

    for root in roots:
        fill(root, [])
    return roots
