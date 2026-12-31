"""DeskIconBox – start the program with:  python main.py   (self-test: python main.py --selftest)"""
import sys

if __name__ == "__main__":
    if "--selftest" in sys.argv:
        from deskiconbox.selftest import run
        sys.exit(run())
    from deskiconbox.app import main
    sys.exit(main())
