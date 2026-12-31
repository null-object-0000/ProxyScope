package main

import (
	"context"
	"errors"
	"maps"
	"slices"
)

func apply(ctx context.Context, old Client, previous map[string]string, best *Candidate, role string) (string, error) {
	current, e := old.routing()
	if e != nil || !old.same() || current.Mode != "rule" || !maps.Equal(current.Groups.selectors(), previous) {
		return "", errors.New("原配置或选择已变化，请重新选优")
	}
	if ctx.Err() != nil {
		return "", ctx.Err()
	}
	c := old
	if old.Profile != best.Profile {
		c, e = selectProfile(best.Profile)
	}
	if e == nil && ctx.Err() == nil {
		rt, err := c.routing()
		g := rt.target(role)
		if err == nil && rt.Mode == "rule" && g != "" {
			_, err = c.change(M{"group": g, "node": best.Name, "profile": best.Profile})
			if err == nil {
				if t, err := c.tunnel(ctx, hosts[role]); err == nil {
					chain, err := c.route(ctx, t)
					t.close()
					if err == nil && chain[0] == best.Name && slices.Contains(chain, g) && c.same() {
						return "已应用并核验 · " + best.Label + " / " + g + " → " + best.Name, nil
					}
				}
			}
		}
	}
	if !old.same() {
		old, e = selectProfile(old.Profile)
	} else {
		e = nil
	}
	if e == nil {
		p, err := old.proxies()
		if err == nil {
			for n, v := range previous {
				if p[n].Now != v && old.same() {
					old.put(n, v)
				}
			}
			p, err = old.proxies()
			if err == nil && maps.Equal(p.selectors(), previous) && old.same() {
				if t, err := old.tunnel(context.Background(), hosts[role]); err == nil {
					t.close()
					return "", errors.New("应用未通过核验，已恢复原配置和选择")
				}
			}
		}
	}
	return "", errors.New("应用失败，未能确认恢复状态，请检查 FlClash")
}
