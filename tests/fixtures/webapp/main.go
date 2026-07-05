package main

import (
	"fmt"
	"os"
)

func main() {
	dsn := os.Getenv("SENTRY_DSN")
	fmt.Println("sentry:", dsn)
}
