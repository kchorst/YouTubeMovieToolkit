"""Windows console entry point for Media Prep without shell interpolation."""
import subprocess
import sys


OPEN_MOVIE_REQUESTED = 42
ANALYSIS_WARNING_PREFIX = "Flipbook analysis completed with warnings:"


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        return 1
    is_analyze = args[0] == "analyze"
    try:
        result = subprocess.run(args[1:], check=False)
        if result.returncode:
            print(f"Media Prep failed (exit {result.returncode}). See the output above.")
        elif not is_analyze:
            if input("Open Create Movie for the selected folder now? (Y/N) ").strip().casefold() == "y":
                return OPEN_MOVIE_REQUESTED
            return 0
        else:
            print("Media Prep analysis completed.")
        input("Press Enter to close this terminal. ")
    except EOFError:
        return int(bool(result.returncode))
    except KeyboardInterrupt:
        return 1
    except OSError as exc:
        print(f"Could not start Media Prep: {exc}", file=sys.stderr)
        try:
            input("Press Enter to close this terminal. ")
        except (KeyboardInterrupt, EOFError):
            pass
        return 1
    return int(bool(result.returncode))


if __name__ == "__main__":
    raise SystemExit(main())
