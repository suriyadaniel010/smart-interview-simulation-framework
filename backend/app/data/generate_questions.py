"""
One-time generator script used to build questions.json.
Not used at runtime -- kept for transparency/reproducibility and so the
question bank can be easily extended by re-running with more topics.
"""
import json

introduction_easy = [
    "Tell me about yourself and why you are interested in Machine Learning.",
    "Walk me through your academic background and any ML projects you've worked on.",
    "What made you choose Machine Learning as a career path?",
    "Tell me about a project you're most proud of.",
    "What are your strengths as an aspiring ML engineer?",
    "Where do you see yourself in the next two years?",
    "Why should we consider you for this Machine Learning Engineer role?",
    "What do you do outside of academics that you think helps you as an engineer?",
    "Describe a time you worked in a team on a technical project.",
    "What is your favorite subject in your curriculum and why?",
]

ml_fundamentals_easy = [
    "What is the difference between supervised and unsupervised learning?",
    "Can you explain what overfitting means in simple terms?",
    "What is a training set and a test set used for?",
    "What is the difference between classification and regression?",
    "Explain what a feature is in a machine learning dataset.",
    "What is the purpose of a loss function?",
    "What does 'label' mean in a supervised learning problem?",
    "What is cross-validation and why is it used?",
    "Explain in simple words what gradient descent does.",
    "What is the difference between a parameter and a hyperparameter?",
    "What is normalization and why do we normalize data?",
    "What is the bias-variance tradeoff?",
    "What is a confusion matrix used for?",
    "Explain precision and recall in simple terms.",
    "What is the difference between accuracy and F1 score?",
    "What does the term 'underfitting' mean?",
    "What is one-hot encoding and when would you use it?",
    "What is the purpose of a validation set?",
    "What is regularization used for in machine learning?",
    "Explain what a neural network is, in simple words.",
    "What is an activation function and why is it needed?",
    "What is the difference between L1 and L2 regularization?",
    "What is feature scaling and why is it important?",
    "Explain what k-fold cross-validation means.",
    "What is the difference between a generative and discriminative model?",
]

ml_fundamentals_medium = [
    "How would you handle missing values in a dataset?",
    "How would you deal with an imbalanced dataset in a classification problem?",
    "What is the vanishing gradient problem and why does it occur?",
    "Explain how a Random Forest reduces overfitting compared to a single decision tree.",
    "What is the difference between bagging and boosting?",
    "How does dropout help prevent overfitting in neural networks?",
    "What is the ROC curve and what does the AUC value tell you?",
    "Explain how batch normalization helps in training deep networks.",
    "What is transfer learning and when would you use it?",
    "How would you choose the number of clusters in K-Means clustering?",
]

algorithms_easy = [
    "Can you explain how a decision tree makes a prediction?",
    "What is K-Nearest Neighbors and how does it work?",
    "Explain how linear regression works in simple terms.",
    "What is logistic regression used for?",
    "How does K-Means clustering group data points?",
    "What is the main idea behind a Support Vector Machine?",
    "Explain how Naive Bayes classifier works.",
    "What is an ensemble method in machine learning?",
    "What is the difference between a decision tree and Random Forest?",
    "How does gradient boosting build its final model?",
    "What is Principal Component Analysis used for?",
    "Explain the working of the Perceptron algorithm.",
]

algorithms_medium = [
    "Why can decision trees easily overfit, and how can you prevent it?",
    "How would you decide between using Random Forest and Gradient Boosting for a problem?",
    "What is the kernel trick in Support Vector Machines?",
    "How does the choice of 'k' affect a K-Nearest Neighbors model?",
    "Explain how backpropagation works in a neural network.",
    "What is the difference between Batch, Stochastic, and Mini-batch Gradient Descent?",
    "How would you evaluate whether PCA has retained enough information?",
    "What are the assumptions of linear regression?",
]

scenario_easy = [
    "Suppose your model performs very well on training data but poorly on test data. What would you check first?",
    "If you were given a dataset with 90% of one class and 10% of another, how would you approach building a classifier?",
    "How would you explain a machine learning model's prediction to a non-technical manager?",
    "If your model's accuracy is high but recall is low for a fraud detection problem, what would concern you?",
    "You are asked to predict house prices. Which type of ML problem is this, and which algorithm would you start with?",
    "Your model works well in testing but performs poorly once deployed. What could be some reasons?",
    "How would you decide which features are most important for your model?",
    "If you had limited labeled data, how would you approach training a good model?",
    "A teammate says the model is 99% accurate on a rare disease detection task. Would you be fully satisfied with that? Why or why not?",
    "How would you monitor a deployed machine learning model over time?",
]

scenario_medium = [
    "You need to deploy a machine learning model that must give predictions within 100 milliseconds. How would that constraint affect your model choice?",
    "Your company wants to build a recommendation system for an e-commerce site with very little user history. How would you approach this cold-start problem?",
    "How would you design an A/B test to check if your new model is actually better than the old one in production?",
    "If retraining your model every day is expensive, how would you decide when retraining is actually necessary?",
]

hr_questions = [
    "How do you handle stress or pressure during tight deadlines?",
    "Tell me about a time you disagreed with a teammate. How did you resolve it?",
    "What motivates you to keep learning new technologies?",
    "How do you prioritize tasks when working on multiple projects?",
    "Describe a situation where you failed at something. What did you learn?",
    "How do you handle feedback or criticism on your work?",
    "What are you doing currently to improve your machine learning skills?",
    "Why do you want to work as a Machine Learning Engineer specifically, rather than a general software engineer?",
    "How would your friends or classmates describe you in three words?",
    "What do you do when you get stuck on a difficult technical problem?",
    "How do you stay updated with the latest developments in AI and ML?",
    "Tell me about a project where you had to learn something completely new.",
    "How comfortable are you working in a team versus working independently?",
    "What kind of work environment helps you perform your best?",
    "If selected, how would you plan your first 90 days in this role?",
]

followups_generic = [
    "Can you explain that with a simple real-world example?",
    "Could you rephrase that in your own words, as if explaining to a fellow student?",
    "Can you give one practical use case where this concept applies?",
    "What would happen if you skipped this step -- any idea?",
    "Is there a simpler way to think about this concept?",
    "Can you compare this briefly with a related concept you know?",
    "What's one advantage and one limitation of this approach?",
    "How would you explain this to someone with no ML background?",
    "Can you walk me through this with a small example dataset?",
    "Would this approach change if the dataset were much larger?",
]

def build(bank_name, questions, round_name, difficulty, category):
    out = []
    for i, q in enumerate(questions):
        qid = f"{bank_name}_{i+1:03d}"
        out.append({
            "id": qid,
            "text": q,
            "round": round_name,
            "difficulty": difficulty,
            "category": category
        })
    return out

bank = []
bank += build("intro", introduction_easy, "introduction", "easy", "introduction")
bank += build("mlf_easy", ml_fundamentals_easy, "ml_fundamentals", "easy", "ml_fundamentals")
bank += build("mlf_med", ml_fundamentals_medium, "ml_fundamentals", "medium", "ml_fundamentals")
bank += build("algo_easy", algorithms_easy, "algorithms", "easy", "algorithms")
bank += build("algo_med", algorithms_medium, "algorithms", "medium", "algorithms")
bank += build("scen_easy", scenario_easy, "scenario", "easy", "scenario")
bank += build("scen_med", scenario_medium, "scenario", "medium", "scenario")
bank += build("hr", hr_questions, "introduction", "easy", "hr")
followups = build("followup", followups_generic, "any", "easy", "followup")

data = {
    "questions": bank,
    "generic_followups": followups
}

with open("questions.json", "w") as f:
    json.dump(data, f, indent=2)

print("Total main questions:", len(bank))
print("Total generic followups:", len(followups))
