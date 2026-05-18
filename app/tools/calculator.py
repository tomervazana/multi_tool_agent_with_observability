from asteval import Interpreter

NAME = "calculator"
DESCRIPTION = (
    "Evaluate a mathematical expression and return the numeric result. "
    "Supports +, -, *, /, **, %, parentheses, and common math functions "
    "(sqrt, sin, cos, log, etc.). Always prefer this for arithmetic."
)
SCHEMA = {
    "type": "object",
    "properties": {
        "expression": {
            "type": "string",
            "description": "A Python-style arithmetic expression, e.g. '0.17 * (250 + 80)'.",
        },
    },
    "required": ["expression"],
}


def run(expression: str) -> dict:
    aeval = Interpreter(minimal=True)
    value = aeval(expression)
    if aeval.error:
        msg = aeval.error[0].get_error()[1]
        raise ValueError(f"calculator error: {msg}")
    return {"value": value, "expression": expression}
