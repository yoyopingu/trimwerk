"""
Printing — its own subsystem, not part of the viewer.

    dialog    what to print, on what, and how
    panes     the controls of that dialog, group by group
    printers  which printers there are and what they can do
    qt_output printing page images through Qt
    preview   the sheet as the printer will produce it
    handling  poster / n-up / booklet PDFs the spooler then sends at 100 %
    content   Acrobat Comments & Forms: form fields, comments, stamps
    spool     sending it: Ghostscript and lp, or Qt
    winspool, gdi_output   the same on Windows: asking the driver, drawing on it

A tab opens the dialog; nothing else here is reachable from the rest of the app.
"""
