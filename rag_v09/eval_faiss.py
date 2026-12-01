"""Run the existing FAISS development benchmark command."""

from rag_v09.evaluate import main as evaluate, run as run_method


def run():
    return run_method("faiss")


def main():
    evaluate("faiss")


if __name__ == "__main__":
    main()
