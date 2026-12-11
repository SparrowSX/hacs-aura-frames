"""Constants for the Aura Frames integration."""

DOMAIN = "aura_frames"

API_BASE_URL = "https://api.pushd.com/v5"
APP_IDENTIFIER = "com.pushd.Framelord"
USER_AGENT = "Aura/4.11.66 (iPad; iOS 26.5.2; Scale/2.00)"
DEFAULT_LOCALE = "de"

CONF_EMAIL = "email"
CONF_PASSWORD = "password"
CONF_FRAME_ID = "frame_id"
CONF_DEVICE_ID = "device_id"
# The session the API hands out at login. Stored so that a restart reuses
# it instead of opening a new one.
CONF_USER_ID = "user_id"
CONF_AUTH_TOKEN = "auth_token"

ATTR_FRAME_ID = "frame_id"
ATTR_ASSET_ID = "asset_id"
ATTR_LANDSCAPE_URL = "landscape_url"

POWER_STATE_NORMAL = "normal"
POWER_STATE_FORCED_OFF = "forced_off"
POWER_STATE_FORCED_ON = "forced_on"

STORAGE_SAVED_SCHEDULE = "saved_schedule"
STORAGE_POWER_STATE = "power_state"

# The schedule the user wants the frame to run: two wall-clock times, held
# in the config entry so that every entity reads the same one and it
# survives a restart. The frame's own record is not that schedule -- the
# switch overwrites one of its times whenever it forces the display, and the
# Aura app writes it too -- so what it reports can only be read as the
# current state, never as the intent.
STORAGE_WANTED_ON = "wanted_on_at"
STORAGE_WANTED_OFF = "wanted_off_at"

# How the display is run. Automatic is the frame's own light sensor; schedule
# is the wanted times; manual is Home Assistant holding the frame to the
# state of the switch, whatever its schedule would otherwise do.
DISPLAY_MODE_AUTOMATIC = "automatic"
DISPLAY_MODE_SCHEDULE = "schedule"
DISPLAY_MODE_MANUAL = "manual"
STORAGE_DISPLAY_MODE = "display_mode"

# Manual mode still speaks the only language the frame has: a sleep window.
# "Always lit" is therefore a window short enough not to matter, parked at
# an hour nobody is looking, and "always dark" is its mirror image -- the
# frame is lit for that one minute instead. A window of zero length would be
# the honest way to say never, but the frame has never been asked what it
# makes of one, and a photo frame that takes it for "always asleep" is a
# worse failure than a minute at three in the morning.
MANUAL_WINDOW_START = "02:59:00"
MANUAL_WINDOW_END = "03:00:00"

# Aura's API is the mobile app's, and the app only talks to it while
# someone has it open. A frame polled around the clock sees far more traffic
# on its account than Aura ever designed for, so this is the slowest the
# poll ever gets and the rate used until the frame has been read once. A
# minute is what the photo on the dashboard is worth: a frame set to change
# every quarter of an hour would otherwise show a picture here that it left
# behind five minutes ago.
UPDATE_INTERVAL_SECONDS = 60

# How fast the frame moves from one photo to the next, in seconds. The frame
# reports its own slideshow setting, so the poll does not have to guess: a
# slideshow quicker than two minutes pulls the poll down with it, and a
# slower one leaves it at the interval above.
SLIDESHOW_INTERVAL_FIELD = "slideshow_interval"

# The fastest the poll may get, however short the slideshow is set. Half the
# slideshow interval keeps what Home Assistant shows less than half a cycle
# behind the frame, but a frame flipping every ten seconds must not turn
# into a request every five.
UPDATE_INTERVAL_FLOOR_SECONDS = 30

# How often the frame is read while Home Assistant itself holds the display
# off. Nothing moves on a dark frame: the slideshow stands still, so the
# photo cannot go stale, and the heartbeat is all that is left worth
# noticing. This is the one dark state worth trusting, because it is Home
# Assistant's own doing. The frame's record carries no field for whether the
# display is lit -- scripts/watch_frame.py watched all ninety of them while
# the frame was switched off and on again at the device, and nothing but the
# impression id moved -- so a frame darkened outside Home Assistant is
# indistinguishable here from a lit one and keeps being read at full rate. A
# press of the switch reads the frame itself, so the rate is back up as soon
# as the display is wanted on, and a tapped dashboard card can still ask for
# a reading in between.
UPDATE_INTERVAL_DARK_SECONDS = 300

# How recently the frame may have been read for an asked-for update to be
# refused. Home Assistant's own homeassistant.update_entity service reaches
# every entity of this integration, so a dashboard card can be wired to
# fetch the current photo on a tap -- and a card tapped twice, or a view
# holding several of these entities, must not turn into a burst of requests.
# A reading younger than this answers the question already.
REQUESTED_UPDATE_FLOOR_SECONDS = 30

# How long a reading may be served after the requests behind it started
# failing. A failed poll used to drop every entity straight to unavailable,
# and a service call that lands in such a window is discarded by Home
# Assistant with "entity not currently available" -- a scheduled switch-on
# simply never happens. The frame's state hardly moves between polls, so
# serving the last reading across a brief outage is both closer to the truth
# and far less disruptive than going dark. A quarter of an hour of it, after
# which something is wrong enough to show. This is a span and not a number
# of failed polls, because the poll rate follows the slideshow and a count
# would quietly mean a different span on every frame.
BRIDGED_OUTAGE_SECONDS = 900

# How stale the frame's own heartbeat may be before it counts as offline.
# Deliberately not derived from the poll interval: how often the frame
# reports in is the frame's business, and a quicker poll here says nothing
# about it. Reading more often than the frame checks in would only make the
# online sensor flap.
ONLINE_GRACE_SECONDS = 900

# How long the client waits before opening another session after the one it
# just opened was rejected.
LOGIN_COOLDOWN_SECONDS = 300

# How long to wait before each repeat of a request that never reached the
# Aura server -- a DNS lookup that timed out, a connection that was refused.
# The host's DNS drops a lookup every so often, and a switch-on that fails on
# one of those is a frame left dark for nothing. A request that got as far as
# the server is never repeated.
CONNECT_RETRY_DELAYS_SECONDS = (2, 5)

# Aura stores the display schedule as two wall-clock times carrying an epoch
# date and a ``Z`` it does not mean. The pair delimits the frame's sleep
# window -- the display is dark from the off time until the on time -- and the
# date is what tells the frame whether that window crosses midnight: the Aura
# app writes the on time on the day after the off time when it does. A pair
# written on the same date describes a window that ends on the same day, so
# dating both 1969-12-31 for an evening-to-morning schedule asks the frame for
# a window that runs backwards.
SCHEDULE_EPOCH_DATE = "1969-12-31"
SCHEDULE_NEXT_DAY_DATE = "1970-01-01"
