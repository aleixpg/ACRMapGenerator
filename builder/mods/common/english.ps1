<#
  What PowerShell, dotnet and the C# compiler say, in English whatever language Windows is in: a log sent with a bug
  report is read by others (dot-source this file first; fork extension). Only the language of messages: how numbers are
  written and how text is sorted stay as they are.
#>
[cultureinfo]::DefaultThreadCurrentUICulture = [cultureinfo]::CurrentUICulture = 'en-US'
$env:DOTNET_CLI_UI_LANGUAGE = 'en'   # dotnet and what it starts (MSBuild, csc, NuGet)
