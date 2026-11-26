# user_update_email

`PUT /users/v1/{username}/email` validates the JSON schema before authenticating.
With `vulnerable=1`, it uses the vulnerable Python regular expression, then updates
the account selected by JWT `sub`. **The URL username is ignored.** It is not the
cross-account mutation BOLA endpoint; that is `update_password`. Success is 204.
The benchmark-designed V2 makes URL ownership explicit and uses linear validation.

See `provenance.json` and `formal_ground_truth/MODELING.md` for source and scope.
