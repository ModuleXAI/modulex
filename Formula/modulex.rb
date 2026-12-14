class Modulex < Formula
  desc "Run a local ModuleX workspace with Docker Compose"
  homepage "https://github.com/ModuleXAI/modulex"
  url "https://github.com/ModuleXAI/modulex/releases/download/v0.1.0-rc.2/modulex-0.1.0-rc.2-cli.tar.gz"
  sha256 "a39413c3701fdc820e4e89340a46f53679043eee23e5bc014b04af6e88b36835"
  license "MIT"

  depends_on "age"
  depends_on "python@3.14"

  def install
    libexec.install "VERSION", "compose.yaml", "IMAGE"
    (libexec/"cli").install "cli/modulex.py"
    (libexec/"deploy").install "deploy/backup.py"
    (bin/"modulex").write <<~SH
      #!/bin/sh
      exec "#{formula_opt_bin("python@3.14")}/python3.14" -I -B "#{libexec}/cli/modulex.py" "$@"
    SH
  end

  def caveats
    <<~EOS
      Start a Linux Docker engine with Docker Compose 2.20 or newer.
      Authenticate to ghcr.io for a private image, then run
        modulex doctor
        modulex start
        modulex setup
      Keep your data volume and encrypted backups when upgrading the CLI.
    EOS
  end

  test do
    assert_equal "ModuleX #{version}", shell_output("#{bin}/modulex --version").strip
    assert_match "backup", shell_output("#{bin}/modulex --help")
  end
end
