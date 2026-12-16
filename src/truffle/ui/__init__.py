"""The curses screens.  Nothing below this package imports it.

    keys        reading keys (PuTTY, xterm, the Linux console, bracketed paste)
    theme       colours and symbols          draw        text that fits its cell
    screen      the frame, messages, windows, the text viewer
    form        the shape every dialog has   dialogs     login, console line, settings
    pages       help, details, log files
    devicelist  the main list as data        listview    what it looks like
    actions     what ssh does from the main screen
    own         your own devices and groups (^N, ^E)
    app         the main screen: its keys and the state they act on
"""
