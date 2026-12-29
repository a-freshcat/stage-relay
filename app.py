import sys

from relay.httpd import main

if __name__ == "__main__":
    # Propagate the exit code. `main()` answers a question the launcher acts on:
    # 0 means this build is what is serving, 3 means a different version holds the
    # port and the user may want to switch. Discarding the return value made every
    # outcome look like success, so the launcher never offered the switch.
    sys.exit(main())
