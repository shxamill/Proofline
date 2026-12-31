"""Create a workspace with the invented QuickBite project, to try Proofline or show it to someone.

python -m evaluations.load_demo
"""

import sys

from database.database import connect, create_workspace
from evaluations.dataset import load_corpus
from retrieval.indexer import index_document

NAME = "QuickBite demo"


def main() -> int:
    with connect() as connection:
        try:
            workspace = create_workspace(connection, NAME)
        except ValueError as error:
            print(error)
            return 1
        index_document(connection, workspace.id, load_corpus())
    print(f"Created the workspace “{NAME}”. Start Proofline with: python -m app")
    return 0


if __name__ == "__main__":
    sys.exit(main())
