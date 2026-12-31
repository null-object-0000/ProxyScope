//go:build !linux

package main

import "errors"

func selectProfile(string) (Client, error) {
	return Client{}, errors.New("切换订阅仅支持 Linux")
}
