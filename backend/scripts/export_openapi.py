"""Print the API schema for the checked-in OpenAPI snapshot."""

import json

from app.main import app


if __name__ == "__main__":
    print(json.dumps(app.openapi(), indent=2, sort_keys=True))
