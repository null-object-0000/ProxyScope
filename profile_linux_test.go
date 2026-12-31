package main

import (
	"bytes"
	"encoding/json"
	"os"
	"path/filepath"
	"testing"
)

func TestProfileUpdate(t *testing.T) {
	newApp(t, true)
	t.Setenv("FLCLASH_INSTALL_DIR", appDir)
	t.Setenv("FLCLASH_API", "")
	t.Setenv("FLCLASH_SECRET", "")
	path := filepath.Join(appDir, "shared_preferences.json")
	data, _ := json.Marshal(M{"other": true, "flutter.config": `{"currentProfileId":123456789012345678,"patchClashConfig":{"mixed-port":7890,"external-controller":":9090","secret":"test"},"appSettingProps":{"other":true}}`})
	if e := os.WriteFile(path, data, 0600); e != nil {
		t.Fatal(e)
	}
	c, e := flClient()
	if e != nil || c.Profile != "123456789012345678" || c.Controller != "127.0.0.1:9090" || c.Token != "test" {
		t.Fatal("preferences", e)
	}
	if e = writeProfile("987654321012345678"); e != nil {
		t.Fatal(e)
	}
	orig, e := os.ReadFile(path + ".flclashctl.bak")
	if e != nil || !bytes.Equal(orig, data) {
		t.Fatal("backup")
	}
	outer, conf, e := preferences()
	if e != nil || string(outer["other"]) != "true" || string(conf["currentProfileId"]) != "987654321012345678" || string(conf["appSettingProps"]) != `{"autoRun":true,"other":true}` {
		t.Fatal("profile change failed", e)
	}
}
