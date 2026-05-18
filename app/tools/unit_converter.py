from pint import UnitRegistry

NAME = "unit_converter"
DESCRIPTION = (
    "Convert a numeric value from one unit to another. Supports length, weight/mass, "
    "temperature, time, volume, speed, and currency (with static reference rates). "
    "Examples: kg -> lb, km -> mile, celsius -> fahrenheit, usd -> eur."
)
SCHEMA = {
    "type": "object",
    "properties": {
        "value": {"type": "number", "description": "The numeric value to convert."},
        "from_unit": {"type": "string", "description": "Source unit, e.g. 'km', 'kg', 'celsius', 'usd'."},
        "to_unit": {"type": "string", "description": "Target unit, e.g. 'mile', 'lb', 'fahrenheit', 'eur'."},
    },
    "required": ["value", "from_unit", "to_unit"],
}

# Static reference rates against USD. Documented as "reference, not live".
_CURRENCY_RATES = {
    "usd": 1.0, "eur": 0.92, "gbp": 0.79, "jpy": 156.0, "ils": 3.65,
    "cad": 1.37, "aud": 1.51, "chf": 0.88, "cny": 7.25, "inr": 83.5,
}

_ureg = UnitRegistry()
# Register currency as dimensionless aliases relative to USD
_ureg.define("usd = [currency]")
for code, rate in _CURRENCY_RATES.items():
    if code == "usd":
        continue
    # 1 usd = rate <code>  =>  <code> = (1/rate) usd
    _ureg.define(f"{code} = {1.0 / rate} usd")


def run(value: float, from_unit: str, to_unit: str) -> dict:
    src = from_unit.strip().lower()
    dst = to_unit.strip().lower()
    # Pint uses "degC"/"degF" for temperatures.
    temp_aliases = {"celsius": "degC", "c": "degC", "fahrenheit": "degF", "f": "degF", "kelvin": "kelvin", "k": "kelvin"}
    src = temp_aliases.get(src, src)
    dst = temp_aliases.get(dst, dst)

    q = _ureg.Quantity(float(value), src)
    converted = q.to(dst)
    note = "currency uses static reference rates" if src in _CURRENCY_RATES or dst in _CURRENCY_RATES else None
    result = {
        "value": float(converted.magnitude),
        "unit": str(converted.units),
        "from": {"value": float(value), "unit": from_unit},
    }
    if note:
        result["note"] = note
    return result
