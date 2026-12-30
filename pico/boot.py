"""Enable the data serial port so our app can talk to the Pico without fighting the REPL."""
import usb_cdc
usb_cdc.enable(console=True, data=True)
