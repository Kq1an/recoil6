"""Enable the second USB serial port (usb_cdc.data) so our app can talk to the Pico without fighting the REPL
on usb_cdc.console.  Runs once at boot, before code.py."""
import usb_cdc
usb_cdc.enable(console=True, data=True)
