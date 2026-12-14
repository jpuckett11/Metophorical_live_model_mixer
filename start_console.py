# Copyright (c) 2026 Obsidian Watch Group. MIT licence: see LICENSE.md. The OWG name and logo are not included: see NOTICE.md.
"""The file Visual Studio starts when you press F5.

It does the same thing as run.bat ("python -m nmc"). Visual Studio wants a
file to start rather than a package name, so this one sits beside the nmc
fldr & hands straight over to it.
"""
from nmc.app import main

if __name__ == "__main__": # the mdl proc loads this file again when it starts; this check stops it opening a second win
    main()
