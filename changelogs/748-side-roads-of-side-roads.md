### Fixed

- **A side road that starts on another side road** (#748) stays after a Save. Only those that met the stage's road within
  30 m were read back from the project, and the next Save left the others out for good.
- **Picking a suggestion in a text box** no longer writes "Cannot read properties of undefined" to the Log (#748).
