//go:build !windows && !linux

package main

func registerLinkHandler() error { return nil }
