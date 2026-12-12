package main

import "strings"

// desktopEntry is the freedesktop .desktop file that lists the app in the menu and opens
// playtogedeck:// links with exe (the link arrives as the first argument, %u).
func desktopEntry(exe, icon string) string {
	return "[Desktop Entry]\n" +
		"Type=Application\n" +
		"Name=PlayTogedeck\n" +
		"Comment=Play on your friend's Steam Deck\n" +
		"Exec=" + desktopQuote(exe) + " %u\n" +
		"Icon=" + desktopString(icon) + "\n" +
		"Terminal=false\n" +
		"Categories=Game;\n" +
		"MimeType=x-scheme-handler/playtogedeck;\n" +
		"StartupWMClass=playtogedeck\n"
}

// desktopQuote quotes one Exec argument: inside double quotes ", `, $ and \ take a backslash, % doubles,
// and the result is then escaped once more as a .desktop string value.
func desktopQuote(arg string) string {
	var b strings.Builder
	b.WriteByte('"')
	for _, r := range arg {
		switch r {
		case '"', '`', '$', '\\':
			b.WriteByte('\\')
			b.WriteRune(r)
		case '%':
			b.WriteString("%%")
		default:
			b.WriteRune(r)
		}
	}
	b.WriteByte('"')
	return desktopString(b.String())
}

// desktopString escapes a .desktop string value (backslash and line breaks).
func desktopString(s string) string {
	return strings.NewReplacer(`\`, `\\`, "\n", `\n`, "\r", `\r`, "\t", `\t`).Replace(s)
}
