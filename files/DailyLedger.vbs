' Daily Ledger launcher - CMD window ke bina app kholta hai (kisi bhi folder / PC par chalta hai)
Set sh = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
here = fso.GetParentFolderName(WScript.ScriptFullName)
sh.CurrentDirectory = here
script = """" & here & "\DailyLedger.pyw" & """"

On Error Resume Next
sh.Run "pythonw " & script, 0, False
If Err.Number <> 0 Then
  Err.Clear
  sh.Run "pyw " & script, 0, False
  If Err.Number <> 0 Then
    MsgBox "Python (pythonw) not found. Install Python and tick 'Add python.exe to PATH'.", 16, "Daily Ledger"
  End If
End If
