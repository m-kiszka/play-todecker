# Setting up invites (one time)

Invites need two things in your Tailscale admin console: a rule that limits what guests can reach,
and an OAuth client the plugin uses to create invite links. You do this once; after that
**Invite a guest** just works.

Guests join your tailnet as devices tagged `tag:playtodecker-guest`. With the rules below they can only
reach Sunshine's streaming ports on the Deck: not your other devices, and not anything else on the Deck.

## 1. Access rules

Find the Deck's address: it's shown as **Deck address** in the plugin (`100.x.y.z`), or in the
[Machines](https://login.tailscale.com/admin/machines) list.

Open [Access controls](https://login.tailscale.com/admin/acls/file) and edit the policy file.
Replace `100.x.y.z` with your Deck's address:

```jsonc
{
	"tagOwners": {
		"tag:playtodecker-guest": ["autogroup:admin"],
	},

	"grants": [
		// Your own devices: full access.
		{"src": ["autogroup:member"], "dst": ["*"], "ip": ["*"]},

		// PlayTodecker guests: only Sunshine's ports on the Deck.
		{
			"src": ["tag:playtodecker-guest"],
			"dst": ["100.x.y.z"],
			"ip":  ["tcp:47984", "tcp:47989", "tcp:48010", "udp:47998-48000", "udp:48002", "udp:48010"],
		},
	],
}
```

If you never changed the policy before, it has an "allow all" rule
(`{"src": ["*"], "dst": ["*"], "ip": ["*"]}`). Remove it: with that rule a guest could reach every
device in your tailnet. If you already have your own rules, keep them and add only the `tagOwners`
entry and the guest grant.

## 2. OAuth client

Open [OAuth clients](https://login.tailscale.com/admin/settings/oauth) and generate a new client with
these scopes:

- Keys, **Auth Keys** (`auth_keys`): write, tag `tag:playtodecker-guest`
- Devices, **Core** (`devices:core`): write, tag `tag:playtodecker-guest`

Copy the client ID and the secret. Tailscale shows the secret only once.

## 3. Give them to the Deck

Typing a long secret on the Deck's keyboard is no fun, so the plugin opens a small page in your home
network instead:

1. In PlayTodecker press **Set up invites**. The plugin shows an address and a 6-digit code.
2. On a PC in the same network, open that address, enter the code, the client ID and the secret,
   and press **Save**.

The page closes after 15 minutes or once you've saved. The secret stays on the Deck and only root can
read it. **Forget API access** removes it again; guests you already invited keep working.
