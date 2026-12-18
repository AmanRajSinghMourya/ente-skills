require "json"
require "open3"
require "tmpdir"
require "yaml"

repo, base, file = ARGV
metadata = JSON.parse(File.read(file))
Dir.chdir(repo)

def capture(*args)
  output, status = Open3.capture2(*args)
  abort "INCOMPLETE: #{args.first} failed" unless status.success?
  output.strip
end

head = capture("git", "rev-parse", "HEAD")
abort "INCOMPLETE: wrong head" unless metadata.delete("head") == head
abort "INCOMPLETE: uncommitted changes" unless capture("git", "status", "--porcelain", "-uno").empty?
merge_base = capture("git", "merge-base", base, head)
abort "INCOMPLETE: empty diff" if capture("git", "diff", "--name-only", merge_base, head).empty?
number = metadata.delete("number") || "pending"
abort "Invalid PR number" unless number == "pending" || number.to_s.match?(/\A[1-9]\d*\z/)
abort "Missing PR metadata" unless %w[title body author].all? { |k| metadata[k].is_a?(String) && !metadata[k].strip.empty? } && metadata["comments"].is_a?(Array)

yaml = capture("git", "show", "#{base}:.github/workflows/codex-review.yml")
steps = YAML.safe_load(yaml).fetch("jobs").fetch("codex-review").fetch("steps")
action = steps.find { |step| step["id"] == "codex" }.fetch("with")
args = JSON.parse(action.fetch("codex-args"))
model = action.fetch("model")[/vars\.CODEX_MODEL \|\| '([^']+)'/, 1]
abort "INCOMPLETE: check changed workflow settings" unless model && args == %w[--ephemeral review -] &&
  action["permission-profile"] == ":read-only" && yaml.include?('model_reasoning_effort = "high"') &&
  yaml.include?('trust_level = "untrusted"') && yaml.include?("include_instructions = false")
model = ENV.fetch("ENTE_CHALLENGE_CODEX_MODEL", model)
abort "Missing review model" if model.strip.empty?
version = action.fetch("codex-version")
abort "Invalid CLI version" unless version.match?(/\A\d+\.\d+\.\d+\z/)
cli = File.expand_path("~/.cache/ente-challenge/#{version}/codex")
cli = "codex" unless File.executable?(cli)
abort "INCOMPLETE: need codex #{version}" unless capture(cli, "--version") == "codex-cli #{version}"

dir = Dir.mktmpdir("challenge-workflow-")
puts "Workflow review: #{merge_base}..#{head} (main #{base}, codex #{version}, #{model}, high) in #{dir}"
File.write("#{dir}/pr-metadata.json", JSON.pretty_generate(metadata))
values = {
  "github.event.pull_request.number" => number,
  "github.event.pull_request.head.sha" => head,
  "steps.review-context.outputs.review-base" => merge_base,
  "runner.temp" => dir
}
prompt = action.fetch("prompt").gsub(/\$\{\{ (.*?) \}\}/) { values.fetch($1).to_s }
abort "INCOMPLETE: unresolved prompt" if prompt.include?('${{')
File.write("#{dir}/prompt.md", prompt)
out = "#{dir}/review-codex.md"
log = File.open("#{dir}/codex.log", "w")
ok = Dir.mktmpdir("review-home-") do |home|
  auth = File.join(ENV.fetch("CODEX_HOME", File.expand_path("~/.codex")), "auth.json")
  File.symlink(auth, "#{home}/auth.json") if File.file?(auth)
  File.write("#{home}/config.toml", <<~TOML)
    model_reasoning_effort = "high"
    [projects.#{repo.to_json}]
    trust_level = "untrusted"
    [skills]
    include_instructions = false
  TOML
  system({"ENTE_CHALLENGE_REVIEWER" => "1", "CODEX_HOME" => home}, cli, "exec",
         "-m", model, "--sandbox", "read-only", "--output-last-message", out, *args,
         in: "#{dir}/prompt.md", out: log, err: log)
end
abort "INCOMPLETE: see #{log.path}" unless ok && File.file?(out) && File.read(out).strip.match?(/\A(?!review incomplete)\S/i)
abort "INCOMPLETE: head changed" unless capture("git", "rev-parse", "HEAD") == head
puts "complete (codex): #{out}"
