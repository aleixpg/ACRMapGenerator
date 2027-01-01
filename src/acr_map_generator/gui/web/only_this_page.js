"use strict";
// The window shows the app's own page only: any other one it went to could ask the app for files as this one does. Shared
// with ACRMG Hub. Windows' web view is held to it from outside too (gui/app.py stay_on_page).

// a file dropped beside the places that take one opened in the window instead of the page
for (const kind of ["dragover", "drop"])
  addEventListener(kind, (e) => {
    if (e.dataTransfer && [...e.dataTransfer.types].includes("Files")) e.preventDefault();
  });

if (window.navigation)
  navigation.addEventListener("navigate", (e) => {
    if (e.cancelable && new URL(e.destination.url).origin !== location.origin) e.preventDefault();
  });
