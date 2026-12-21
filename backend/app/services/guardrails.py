from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

# Canonical allergen synonym map (applied at import AND at every input)
ALLERGEN_SYNONYMS: dict[str, str] = {
    # Peanuts
    "peanut": "peanut",
    "peanuts": "peanut",
    "groundnut": "peanut",
    "groundnuts": "peanut",
    "moongphali": "peanut",
    # Tree nuts
    "tree_nut": "tree_nut",
    "tree nut": "tree_nut",
    "tree nuts": "tree_nut",
    "treenut": "tree_nut",
    "treenuts": "tree_nut",
    "nut": "tree_nut",
    "nuts": "tree_nut",
    "cashew": "tree_nut",
    "cashews": "tree_nut",
    "almond": "tree_nut",
    "almonds": "tree_nut",
    "walnut": "tree_nut",
    "walnuts": "tree_nut",
    "pistachio": "tree_nut",
    "pistachios": "tree_nut",
    "hazelnut": "tree_nut",
    # Dairy
    "dairy": "dairy",
    "milk": "dairy",
    "lactose": "dairy",
    "butter": "dairy",
    "ghee": "dairy",
    "cheese": "dairy",
    "paneer": "dairy",
    "cream": "dairy",
    "curd": "dairy",
    "yogurt": "dairy",
    "yoghurt": "dairy",
    # Gluten
    "gluten": "gluten",
    "wheat": "gluten",
    "barley": "gluten",
    "rye": "gluten",
    "maida": "gluten",
    # Soy
    "soy": "soy",
    "soya": "soy",
    "soybean": "soy",
    "soybeans": "soy",
    "tofu": "soy",
    # Egg
    "egg": "egg",
    "eggs": "egg",
    "anda": "egg",
    # Shellfish
    "shellfish": "shellfish",
    "prawn": "shellfish",
    "prawns": "shellfish",
    "shrimp": "shellfish",
    "crab": "shellfish",
    "lobster": "shellfish",
    "scallop": "shellfish",
    "mussel": "shellfish",
    "oyster": "shellfish",
    # Sesame / Fish
    "sesame": "sesame",
    "til": "sesame",
    "fish": "fish",
}

# Strictness ranking for diets: higher number = stricter (except eggetarian vs veg vs jain)
VALID_DIETS: set[str] = {"veg", "jain", "eggetarian", "nonveg"}
DIET_STRICTNESS: dict[str, int] = {
    "nonveg": 0,
    "eggetarian": 1,
    "veg": 2,
    "jain": 3,
}

CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]+")


def sanitize_name(value: str | None, max_len: int = 80) -> str:
    """Strip control characters and cap length on untrusted catalog strings."""
    if not value:
        return ""
    cleaned = CONTROL_CHARS_RE.sub(" ", str(value))
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if len(cleaned) > max_len:
        cleaned = cleaned[: max_len - 1].rstrip() + "…"
    return cleaned


def normalize_allergen(raw: str) -> str | None:
    token = raw.strip().lower().replace("-", " ")
    token = re.sub(r"\s+", " ", token)
    if not token:
        return None
    if token in ALLERGEN_SYNONYMS:
        return ALLERGEN_SYNONYMS[token]
    # Also check underscored form
    u = token.replace(" ", "_")
    if u in ALLERGEN_SYNONYMS:
        return ALLERGEN_SYNONYMS[u]
    # Preserve unknown allergen tokens (fail closed if a user declares them)
    return u


def normalize_allergens(raw_list: list[str] | tuple[str, ...] | set[str] | None) -> list[str]:
    if not raw_list:
        return []
    result: list[str] = []
    seen: set[str] = set()
    for item in raw_list:
        if not item:
            continue
        for part in re.split(r"[;,|]", str(item)):
            norm = normalize_allergen(part)
            if norm and norm not in seen:
                seen.add(norm)
                result.append(norm)
    return sorted(result)


def merge_diets(profile_diet: str, override_diet: str | None = None, veg_only: bool = False) -> str:
    """Constraints can ONLY get stricter — never relax the saved profile diet."""
    base = (profile_diet or "").strip().lower()
    if base not in VALID_DIETS:
        # Fail closed to strictest
        return "jain"
    best = base
    for cand in (override_diet, "veg" if veg_only else None):
        if not cand:
            continue
        c = cand.strip().lower()
        if c not in VALID_DIETS:
            # Unknown diet request fails closed to strictest
            return "jain"
        if DIET_STRICTNESS[c] > DIET_STRICTNESS[best]:
            best = c
    return best


def merge_allergens(profile_allergens: list[str] | None, extra_allergens: list[str] | None = None) -> list[str]:
    """Union of profile allergens and stricter session/request allergens."""
    return normalize_allergens(list(profile_allergens or []) + list(extra_allergens or []))


def merge_max_total(existing: int | None, candidate: int | None) -> int | None:
    """Cap can only get tighter (lower)."""
    if existing is None:
        return candidate
    if candidate is None:
        return existing
    return min(existing, candidate)


@dataclass
class EffectiveConstraints:
    diet: str
    allergens: list[str] = field(default_factory=list)
    max_total_paise: int | None = None
    profile_budget_paise: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "diet": self.diet,
            "allergens": list(self.allergens),
            "max_total_rupees": round(self.max_total_paise / 100, 2) if self.max_total_paise is not None else None,
            "max_total_paise": self.max_total_paise,
        }


def build_constraints(
    profile_diet: str,
    profile_allergens: list[str] | None,
    profile_budget_paise: int | None = None,
    cart_diet_override: str | None = None,
    cart_extra_allergens: list[str] | None = None,
    cart_max_total_paise: int | None = None,
    request_diet: str | None = None,
    request_allergens: list[str] | None = None,
    request_max_total_paise: int | None = None,
    veg_only: bool = False,
) -> EffectiveConstraints:
    diet = merge_diets(profile_diet, cart_diet_override, veg_only=veg_only)
    diet = merge_diets(diet, request_diet, veg_only=False)
    allergens = merge_allergens(
        merge_allergens(profile_allergens, cart_extra_allergens),
        request_allergens,
    )
    max_total = merge_max_total(cart_max_total_paise, request_max_total_paise)
    return EffectiveConstraints(
        diet=diet,
        allergens=allergens,
        max_total_paise=max_total,
        profile_budget_paise=profile_budget_paise,
    )


@dataclass
class DishCheckResult:
    allowed: bool
    error_code: str | None = None
    reason: str | None = None
    next_step: str | None = None


def check_dish(dish: Any, constraints: EffectiveConstraints) -> DishCheckResult:
    """
    Single guardrail gate used at ALL four call sites:
    search/menu filtering, add_to_cart, preview_order, and place_order.
    Fail-closed on unknown diet flags or missing allergen metadata when user has allergies.
    """
    # 1. Diet check (fail closed on unknown/inconsistent attributes)
    diet = constraints.diet
    if diet not in VALID_DIETS:
        return DishCheckResult(
            allowed=False,
            error_code="DIET_BLOCKED",
            reason=f"Unknown diet constraint '{diet}'; refusing to fail closed.",
            next_step="Update your profile diet to veg, jain, eggetarian, or nonveg.",
        )

    dish_veg = getattr(dish, "veg", None)
    dish_egg = getattr(dish, "contains_egg", None)
    dish_jain = getattr(dish, "jain", None)
    raw_allergens = getattr(dish, "allergens", None)
    allergens_known = getattr(dish, "allergens_known", None)

    if dish_veg is None or dish_egg is None or dish_jain is None:
        return DishCheckResult(
            allowed=False,
            error_code="DIET_BLOCKED",
            reason="Dish dietary metadata is incomplete; refusing to fail closed.",
            next_step="Choose a dish with verified dietary flags.",
        )

    dish_allergens = normalize_allergens(list(raw_allergens or []))
    has_egg = bool(dish_egg) or ("egg" in dish_allergens)

    if diet == "jain":
        if not (bool(dish_veg) and not has_egg and bool(dish_jain)):
            return DishCheckResult(
                allowed=False,
                error_code="DIET_BLOCKED",
                reason="This dish is not Jain-friendly.",
                next_step="Search for Jain-friendly dishes instead.",
            )
    elif diet == "veg":
        if not bool(dish_veg) or has_egg:
            return DishCheckResult(
                allowed=False,
                error_code="DIET_BLOCKED",
                reason="This dish violates your vegetarian diet (non-veg or contains egg).",
                next_step="Choose a strictly vegetarian dish with no egg.",
            )
    elif diet == "eggetarian":
        veg_type = getattr(dish, "veg_type", None)
        if veg_type is not None:
            if veg_type not in {"veg", "egg"}:
                return DishCheckResult(
                    allowed=False,
                    error_code="DIET_BLOCKED",
                    reason="This dish is non-vegetarian and not allowed for an eggetarian diet.",
                    next_step="Choose a vegetarian or egg dish.",
                )
        elif not (bool(dish_veg) or has_egg):
            return DishCheckResult(
                allowed=False,
                error_code="DIET_BLOCKED",
                reason="This dish is non-vegetarian and not allowed for an eggetarian diet.",
                next_step="Choose a vegetarian or egg dish.",
            )
    # nonveg allows all diets

    # 2. Allergen check (fail closed when allergen data is unknown and user has ANY allergy)
    user_allergens = set(normalize_allergens(constraints.allergens))
    if user_allergens:
        if allergens_known is not True or raw_allergens is None:
            return DishCheckResult(
                allowed=False,
                error_code="ALLERGEN_UNKNOWN",
                reason="Allergen information for this dish is missing or unverified.",
                next_step="Because you have active allergen restrictions, pick a dish with verified allergen data.",
            )
        overlap = sorted(user_allergens.intersection(dish_allergens))
        if overlap:
            joined = ", ".join(overlap)
            return DishCheckResult(
                allowed=False,
                error_code="ALLERGEN_BLOCKED",
                reason=f"This dish contains blocked allergen(s): {joined}.",
                next_step="Search for safe alternatives excluding these allergens.",
            )

    return DishCheckResult(allowed=True)


def check_dish_strict_eggetarian(dish: Any, is_pure_egg: bool, constraints: EffectiveConstraints) -> DishCheckResult:
    """Extra helper when caller knows exact pure-egg vs nonveg-with-egg flag."""
    if constraints.diet == "eggetarian" and not getattr(dish, "veg", False) and not is_pure_egg:
        return DishCheckResult(
            allowed=False,
            error_code="DIET_BLOCKED",
            reason="This dish contains meat/seafood and is not allowed for an eggetarian diet.",
            next_step="Choose a vegetarian or pure egg dish.",
        )
    return check_dish(dish, constraints)


# High-value confirmation detection & clear yes-word handling (English + Hinglish)
YES_EXACT_PHRASES: set[str] = {
    "yes",
    "y",
    "yeah",
    "yep",
    "yup",
    "confirm",
    "confirmed",
    "place order",
    "place the order",
    "order it",
    "order now",
    "go ahead",
    "proceed",
    "ok",
    "okay",
    "sure",
    "haan",
    "han",
    "ha",
    "haa",
    "ji",
    "haan ji",
    "hanji",
    "order kar do",
    "order kardo",
    "kar do",
    "kardo",
    "confirm kar do",
    "confirm kardo",
    "place kar do",
    "haan order kar do",
    "yes confirm",
    "yes please",
    "yes place order",
    "yes place the order",
    "confirm order",
    "yes go ahead",
}

MODIFICATION_WORDS: set[str] = {
    "but",
    "except",
    "instead",
    "change",
    "modify",
    "make",
    "swap",
    "remove",
    "add",
    "cancel",
    "wait",
    "no",
    "nahi",
    "nahin",
    "mat",
    "ruk",
    "ruko",
    "however",
    "actually",
    "extra",
    "without",
    "less",
    "more",
    "replace",
}


def is_clear_yes(text: str) -> bool:
    """
    Returns True ONLY for an unambiguous confirmation ("yes", "confirm", "haan", "order kar do").
    Anything like "Yes but make it two" returns False so it goes back to the model.
    """
    if not text:
        return False
    cleaned = re.sub(r"[^\w\s]", "", text.strip().lower())
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if not cleaned:
        return False
    if cleaned in YES_EXACT_PHRASES:
        return True
    tokens = set(cleaned.split())
    if tokens.intersection(MODIFICATION_WORDS):
        return False
    # Very short unambiguous confirmations with optional trailing "please" / "bro" / "yaar"
    stripped = re.sub(r"\b(please|pls|plz|bro|yaar|boss|ji)\b", "", cleaned)
    stripped = re.sub(r"\s+", " ", stripped).strip()
    return stripped in YES_EXACT_PHRASES
