"""A dependency-free host application used by the Antness Linux example."""


def describe() -> str:
    return "Antness Linux host reference"


if __name__ == "__main__":
    print(describe())
