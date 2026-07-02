#!/bin/bash
# push-to-github.sh - One-command GitHub setup

set -e

echo "🚀 MLCAD Contest Repository - GitHub Push Setup"
echo "=============================================="
echo ""

# Step 1: Verify repo exists
if [ ! -d "/root/mlcad-contest-github" ]; then
    echo "❌ Repository not found at /root/mlcad-contest-github"
    exit 1
fi

cd /root/mlcad-contest-github
echo "✅ Repository found: $(pwd)"
echo ""

# Step 2: Check if git is initialized
if [ ! -d ".git" ]; then
    echo "📝 Initializing git repository..."
    git init
    git config user.name "MLCAD Contributor"
    git config user.email "contributor@research.edu"
    echo "✅ Git initialized"
else
    echo "✅ Git already initialized"
fi
echo ""

# Step 3: Add all files
echo "📄 Adding files to git..."
git add .
echo "✅ Files added"
echo ""

# Step 4: Create initial commit
echo "💾 Creating initial commit..."
git commit -m "Initial commit: MLCAD 2026 Agentic Algorithm Discovery for Timing Optimization" || echo "⚠️  Commit skipped (maybe already committed)"
echo "✅ Committed"
echo ""

# Step 5: Show next steps
echo "📌 NEXT STEPS TO PUSH TO GITHUB:"
echo "================================"
echo ""
echo "1. Create a NEW repository on GitHub:"
echo "   → Go to https://github.com/new"
echo "   → Repository name: mlcad-contest (or your choice)"
echo "   → Description: LLM-driven timing optimization for OpenROAD"
echo "   → Make it PUBLIC (so you can share)"
echo "   → DO NOT initialize with README/LICENSE (we have these)"
echo ""
echo "2. Copy the HTTPS or SSH URL from GitHub"
echo ""
echo "3. Run ONE of these commands:"
echo "   # For HTTPS (easier):"
echo "   git remote add origin https://github.com/YOUR_USERNAME/mlcad-contest.git"
echo "   git branch -M main"
echo "   git push -u origin main"
echo ""
echo "   # OR for SSH (if keys configured):"
echo "   git remote add origin git@github.com:YOUR_USERNAME/mlcad-contest.git"
echo "   git branch -M main"
echo "   git push -u origin main"
echo ""
echo "4. Done! Share your repo link:"
echo "   → https://github.com/YOUR_USERNAME/mlcad-contest"
echo ""
echo "✨ Good luck with interviews!"
